import json
from datetime import date

import httpx
import pytest

from genomic_evidence_agent.config import Settings
from genomic_evidence_agent.jobs import weekly_pubmed as job
from genomic_evidence_agent.tools import pubmed

TODAY = date(2026, 12, 22)

XML = """<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle><MedlineCitation><PMID>111</PMID><Article>
    <Journal><ISOAbbreviation>Genet Med</ISOAbbreviation><JournalIssue><PubDate><Year>2026</Year></PubDate></JournalIssue></Journal>
    <ArticleTitle>Reclassification of BRCA1 VUS</ArticleTitle>
    <Abstract><AbstractText>We reclassified BRCA1 c.68_69del and 40 other VUS.</AbstractText></Abstract>
  </Article></MedlineCitation></PubmedArticle>
  <PubmedArticle><MedlineCitation><PMID>222</PMID><Article>
    <Journal><Title>Hum Mutat</Title><JournalIssue><PubDate><Year>2027</Year><Month>Mar</Month></PubDate></JournalIssue></Journal>
    <ArticleTitle>A functional assay for TP53 variants</ArticleTitle>
  </Article></MedlineCitation></PubmedArticle>
</PubmedArticleSet>"""


def _ncbi(requests):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if "esearch" in request.url.path:
            return httpx.Response(200, json={"esearchresult": {"count": "2", "idlist": ["111", "222"]}})
        return httpx.Response(200, text=XML)

    return httpx.Client(transport=httpx.MockTransport(handler))


def _labeler(articles):
    return [
        job.ArticleLabels(category="reclassification", genes=["BRCA1", "BRCA2"],
                          variants=["c.68_69del", "c.5266dupC"], summary="The authors report 41 reclassified VUS."),
        None,  # a failed labelling call
    ]


def _settings(tmp_path, **extra):
    return Settings(reports_dir=tmp_path, ncbi_api_key="secret", ncbi_email="me@example.org", **extra)


def test_first_run_covers_the_last_seven_days_through_yesterday():
    assert job.date_range({}, TODAY, 7) == (date(2026, 12, 15), date(2026, 12, 21), 7)


def test_later_runs_start_the_day_after_the_last_covered_day():
    state = {"covered_through": "2026-12-10"}
    assert job.date_range(state, TODAY, 7) == (date(2026, 12, 11), date(2026, 12, 21), 11)


def test_run_searches_by_date_added_and_writes_the_report(tmp_path):
    requests = []
    result = job.run(_settings(tmp_path), today=TODAY, labeler=_labeler, client=_ncbi(requests))

    search = requests[0].url.params
    assert search["datetype"] == "edat"
    assert (search["mindate"], search["maxdate"]) == ("2026/12/15", "2026/12/21")
    assert search["term"].endswith("NOT preprint[pt]")
    assert requests[1].url.params["id"] == "111,222"

    assert result.total == 2 and [a["pmid"] for a in result.articles] == ["111", "222"]
    # Genes and variants that are not in the title or abstract are dropped.
    assert result.articles[0]["labels"]["genes"] == ["BRCA1"]
    assert result.articles[0]["labels"]["variants"] == ["c.68_69del"]
    assert result.articles[1]["labels"] is None

    assert sorted(path.name for path in tmp_path.iterdir()) == ["state.json", "weekly"]
    report = (tmp_path / "weekly" / "2026-12-21.md").read_text()
    assert "2026-12-15 to 2026-12-21" in report and "not a clinical" in report
    assert "**reclassification** · genes: BRCA1 · variants: `c.68_69del`" in report
    assert "Not labelled." in report
    lines = (tmp_path / "weekly" / "2026-12-21.jsonl").read_text().splitlines()
    assert [json.loads(line)["pmid"] for line in lines] == ["111", "222"]
    assert json.loads((tmp_path / "state.json").read_text())["covered_through"] == "2026-12-21"


def test_run_waits_until_enough_days_have_passed(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"covered_through": "2026-12-18"}))
    requests = []
    result = job.run(_settings(tmp_path), today=TODAY, client=_ncbi(requests))
    assert result.skipped and "3 new day(s)" in result.skipped
    assert requests == []

    forced = job.run(_settings(tmp_path), today=TODAY, force=True, client=_ncbi(requests))
    assert (forced.start, forced.end) == (date(2026, 12, 19), date(2026, 12, 21))


def test_run_after_covering_yesterday_does_nothing(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"covered_through": "2026-12-21"}))
    assert job.run(_settings(tmp_path), today=TODAY, force=True, client=_ncbi([])).skipped


def test_notify_posts_markdown_to_the_topic(tmp_path):
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    job.notify(_settings(tmp_path), "Title", "body", client=client)
    assert sent == []  # no topic, nothing sent

    job.notify(_settings(tmp_path, ntfy_topic="my-topic"), "Title", "- **x**", client=client)
    assert str(sent[0].url) == "https://ntfy.sh/my-topic"
    assert sent[0].headers["Markdown"] == "yes" and sent[0].content == b"- **x**"


def test_notification_text_stays_under_the_ntfy_limit(tmp_path):
    articles = [{"pmid": str(i), "title": "A long title " * 10, "labels": None} for i in range(100)]
    result = job.RunResult(start=date(2026, 12, 15), end=date(2026, 12, 21), total=100,
                           articles=articles, report=tmp_path / "2026-12-21.md")
    text = job.notification_text(result)
    assert len(text.encode("utf-8")) <= job.NTFY_MAX_BYTES
    assert text.startswith("100 new article(s)") and "more in 2026-12-21.md" in text


def test_errors_do_not_carry_the_ncbi_key():
    message = "Server error '500' for url 'https://x/esearch.fcgi?tool=t&email=me%40x.org&api_key=abc123&db=pubmed'"
    assert pubmed.redact(message) == "Server error '500' for url 'https://x/esearch.fcgi?tool=t&email=***&api_key=***&db=pubmed'"


def test_search_error_returned_to_the_agent_hides_the_key():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(400)))
    result = pubmed.search_pubmed("BRCA1", api_key="abc123", client=client)
    assert "abc123" not in result["error"] and "api_key=***" in result["error"]


@pytest.mark.parametrize("argv", [["--due"]])
def test_due_exit_code(tmp_path, monkeypatch, argv):
    monkeypatch.setattr(job, "get_settings", lambda: _settings(tmp_path))
    assert job.main(argv) == 0  # no state yet: due
    (tmp_path / "state.json").write_text(json.dumps({"covered_through": date.today().isoformat()}))
    assert job.main(argv) == 1
