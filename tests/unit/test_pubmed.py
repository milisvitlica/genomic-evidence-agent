import json
import os
from pathlib import Path

import httpx
import pytest

from genomic_evidence_agent.tools import pubmed
from genomic_evidence_agent.tools.pubmed import get_article_details, parse_pubmed_summary, search_pubmed

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_parse_pubmed_summary_keeps_pmid_order():
    """Parsed articles follow the order of the PMID list, not the order of the response."""
    payload = {
        "result": {
            "uids": ["2", "1"],
            "1": {
                "title": "First paper",
                "source": "Nat Genet",
                "pubdate": "2020 Jan",
                "authors": [{"name": "Ada A"}, {"name": "Bea B"}],
                "articleids": [{"idtype": "doi", "value": "10.1/first"}],
            },
            "2": {
                "title": "Second paper",
                "source": "Science",
                "pubdate": "2021",
                "authors": [],
                "articleids": [],
            },
        }
    }
    articles = parse_pubmed_summary(payload, ["2", "1"])
    assert [article["pmid"] for article in articles] == ["2", "1"]
    assert articles[1]["doi"] == "10.1/first"
    assert articles[1]["authors"] == ["Ada A", "Bea B"]


def test_search_pubmed_uses_esearch_then_esummary():
    """search_pubmed calls esearch, then esummary, and returns the parsed articles."""
    def handler(request: httpx.Request) -> httpx.Response:
        """Fake NCBI: esearch returns one id and esummary returns its summary."""
        if request.url.path.endswith("/esearch.fcgi"):
            assert request.url.params["term"] == "(BRCA1) NOT preprint[pt]"
            assert request.url.params["api_key"] == "secret"
            return httpx.Response(200, json={"esearchresult": {"idlist": ["42"]}})
        body = {
            "result": {
                "42": {
                    "title": "BRCA1 study",
                    "source": "Nature",
                    "pubdate": "2024",
                    "authors": [{"name": "Lee L"}],
                    "articleids": [{"idtype": "pubmed", "value": "42"}],
                }
            }
        }
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        payload = search_pubmed("BRCA1", max_results=3, api_key="secret", client=client)
    expected = json.loads((FIXTURES / "pubmed_search_expected.json").read_text(encoding="utf-8"))
    assert payload["query"] == expected["query"]
    assert payload["n_results"] == expected["n_results"]
    article = payload["articles"][0]
    expected_article = expected["articles"][0]
    assert article["pmid"] == expected_article["pmid"]
    assert article["title"] == expected_article["title"]
    assert article["journal"] == expected_article["journal"]


def test_search_pubmed_can_include_preprints():
    """With include_preprints the search term is sent unchanged."""
    terms: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """Fake NCBI esearch: record the term and find nothing."""
        terms.append(request.url.params["term"])
        return httpx.Response(200, json={"esearchresult": {"idlist": []}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        payload = search_pubmed("BRCA1", include_preprints=True, client=client)
    assert terms == ["BRCA1"]
    assert payload == {"query": "BRCA1", "n_results": 0, "articles": []}


ARTICLE_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>28061825</PMID>
      <Article>
        <Journal>
          <ISOAbbreviation>BMC Med Genet</ISOAbbreviation>
          <JournalIssue>
            <PubDate><Year>2017</Year><Month>Jan</Month><Day>7</Day></PubDate>
          </JournalIssue>
        </Journal>
        <ArticleTitle>New CDH3 mutation in the first Spanish case of hypotrichosis with juvenile macular dystrophy, a case report.</ArticleTitle>
        <Abstract>
          <AbstractText Label="BACKGROUND">A CDH3 case.</AbstractText>
          <AbstractText Label="CONCLUSION">The variant was reported.</AbstractText>
        </Abstract>
        <AuthorList>
          <Author><LastName>Blanco-Kelly</LastName><ForeName>F</ForeName></Author>
          <Author><LastName>Ayuso</LastName><ForeName>C</ForeName></Author>
        </AuthorList>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">28061825</ArticleId>
        <ArticleId IdType="doi">10.1186/s12881-016-0364-5</ArticleId>
      </ArticleIdList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""


def test_get_article_details_reads_metadata_and_abstract():
    """get_article_details returns metadata and abstract matching the saved fixture."""
    def handler(request: httpx.Request) -> httpx.Response:
        """Fake NCBI efetch: check the request and return sample article XML."""
        assert request.url.path.endswith("/efetch.fcgi")
        assert request.url.params["id"] == "28061825"
        assert request.url.params["db"] == "pubmed"
        assert request.url.params["retmode"] == "xml"
        assert request.url.params["api_key"] == "secret"
        return httpx.Response(200, text=ARTICLE_XML)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        payload = get_article_details("PMID: 28061825", api_key="secret", client=client)
    expected = json.loads((FIXTURES / "pubmed_article_expected.json").read_text(encoding="utf-8"))
    assert payload == expected


def test_get_article_details_rejects_a_missing_pmid():
    """A blank PMID returns an error without making a request."""
    assert get_article_details("   ")["error"] == "Provide a PubMed PMID."


def test_get_article_details_reports_an_unknown_pmid():
    """A PMID with no record in the response returns a ``No PubMed record`` error."""
    def handler(request: httpx.Request) -> httpx.Response:
        """Fake NCBI efetch: return an empty article set."""
        return httpx.Response(200, text="<PubmedArticleSet></PubmedArticleSet>")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        payload = get_article_details("999", client=client)
    assert payload["pmid"] == "999"
    assert "No PubMed record" in payload["error"]


def _flaky_ncbi(responses):
    """Fake NCBI that answers each request with the next item: a status code or an exception."""
    queue = list(responses)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """Return or raise the next queued answer; a 200 is an empty search result."""
        calls.append(request.url.path)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        status, headers = item if isinstance(item, tuple) else (item, {})
        return httpx.Response(status, headers=headers, json={"esearchresult": {"idlist": []}})

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


@pytest.fixture
def sleeps(monkeypatch):
    """Record retry delays instead of sleeping."""
    recorded: list[float] = []
    monkeypatch.setattr(pubmed, "_sleep", recorded.append)
    return recorded


def test_search_retries_a_server_error(sleeps):
    """A 500 is retried after 1 s and the second answer is used."""
    client, calls = _flaky_ncbi([500, 200])
    with client:
        payload = search_pubmed("BRCA1", client=client)
    assert payload["n_results"] == 0 and "error" not in payload
    assert len(calls) == 2
    assert sleeps == [1.0]


def test_search_honours_retry_after_on_429(sleeps):
    """A 429 waits as long as the Retry-After header asks."""
    client, _ = _flaky_ncbi([(429, {"Retry-After": "3"}), 200])
    with client:
        assert "error" not in search_pubmed("BRCA1", client=client)
    assert sleeps == [3.0]


def test_search_retries_a_network_error(sleeps):
    """A dropped connection is retried."""
    client, calls = _flaky_ncbi([httpx.ConnectError("reset"), 200])
    with client:
        assert "error" not in search_pubmed("BRCA1", client=client)
    assert len(calls) == 2


def test_search_gives_up_after_the_last_retry(sleeps):
    """A server that keeps failing gets four attempts, then the tool returns an error."""
    client, calls = _flaky_ncbi([503, 503, 503, 503])
    with client:
        payload = search_pubmed("BRCA1", client=client)
    assert "503" in payload["error"]
    assert len(calls) == 4
    assert sleeps == [1.0, 2.0, 4.0]


def test_a_bad_request_is_not_retried(sleeps):
    """A 400 means the request itself is wrong, so it fails at once."""
    client, calls = _flaky_ncbi([400])
    with client:
        payload = search_pubmed("BRCA1", client=client)
    assert "400" in payload["error"]
    assert len(calls) == 1 and sleeps == []


def test_article_details_retries_a_server_error(sleeps):
    """get_article_details retries too."""
    queue = [500, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        """Fail once, then return the sample article."""
        status = queue.pop(0)
        return httpx.Response(status, text=ARTICLE_XML if status == 200 else "")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        payload = get_article_details("28061825", client=client)
    assert payload["pmid"] == "28061825" and "error" not in payload
    assert sleeps == [1.0]


def test_pubmed_functions_do_not_import_the_dataset_code():
    """A PubMed-only script (such as a scheduled article search) must not pull in pandas or the parquet tables."""
    import subprocess
    import sys

    code = (
        "import sys, genomic_evidence_agent.tools.pubmed\n"
        "heavy = sorted(m for m in sys.modules if m.split('.')[0] in {'pandas', 'pyarrow'}"
        " or m == 'genomic_evidence_agent.tools.classifier')\n"
        "print(','.join(heavy))"
    )
    src = str(Path(__file__).resolve().parents[2] / "src")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                            env={**os.environ, "PYTHONPATH": src})
    assert result.stdout.strip() == ""
