"""Golden questions graded for evidence, tool choice, and answer fidelity.

Offline tests (no model call): check that the system prompt still states the rules the
cases rely on, run each case's scripted tool calls against the classifier tables and a
mocked PubMed response, and check the grader accepts a good answer and rejects a bad one.

The last test asks the real agent each question EVAL_REPEATS times (default 3), grades
the tools it chose and each answer, and writes outputs/evals/report.md. It is skipped
unless EVAL_AGENT=1.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from genomic_evidence_agent.agent.prompts import SYSTEM_PROMPT
from genomic_evidence_agent.tools.pubmed import get_article_details, search_pubmed
from grading import (
    CASES_PATH,
    grade_answer,
    grade_evidence,
    grade_tools,
    load_golden,
    map_agent_outputs,
    render_answer,
    write_agent_report,
)

_SECRET = re.compile(r"sk-[A-Za-z0-9_\-\*\.]+")
_PUBMED_TOOLS = {"search_pubmed", "get_article_details"}
# PMIDs the offline PubMed mock returns. They are not real articles.
_MOCK_PMIDS = ("90000001", "90000002")

GOLDEN = load_golden()
CASES = GOLDEN["cases"]


@pytest.fixture(scope="module")
def tables(catalog):
    """The two classifier tables read straight from parquet, for ``from_data`` evidence."""
    import pandas as pd

    from genomic_evidence_agent.tools.classifier import JOINED_TABLE, SCORED_VUS_TABLE

    return {
        "joined": pd.read_parquet(catalog.paths[JOINED_TABLE]),
        "vus": pd.read_parquet(catalog.paths[SCORED_VUS_TABLE]),
    }


def test_prompt_still_states_the_rules_the_cases_rely_on():
    """The system prompt contains every rule the golden cases rely on."""
    missing = [rule for rule in GOLDEN["prompt_must_include"] if rule not in SYSTEM_PROMPT]
    assert missing == []


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_scripted_calls_satisfy_the_tool_rules(case):
    """Each case's scripted tool calls meet its tool requirements."""
    assert grade_tools(case["calls"], case) == []


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_golden_retrieval_and_answer_checks(case, request):
    """Retrieval matches the expected evidence, the reference answer passes, and the unfaithful answer fails."""
    outputs = _execute(case, request)
    from_data = any(spec.get("from_data") for spec in case["evidence"])
    assert grade_evidence(outputs, case, request.getfixturevalue("tables") if from_data else None) == []
    reference = render_answer(case["reference_answer"], outputs, case)
    assert grade_answer(reference, outputs, case) == [], reference
    assert grade_answer(case["unfaithful_answer"], outputs, case) != []


def test_a_short_brca2_page_does_not_count_as_the_full_tool_plan():
    """One page of 10 BRCA2 results must not satisfy the case's required tool plan."""
    case = _case("brca2-pathogenic-page")
    short = [{"tool": "query_joined_dataset", "args": {"gene": "BRCA2", "label": "pathogenic", "limit": 10}}]
    assert grade_tools(short, case) != []


def test_a_pmid_from_get_article_details_counts_as_evidence():
    """A PMID the agent fetched directly, not found by search, is not flagged as invented."""
    case = {"id": "direct-pmid", "answer": {"forbid_pmid": True, "cite_pmid": True}}
    details = {"pmid": "12345678", "title": "A title", "abstract": "An abstract."}
    assert grade_answer("PMID 12345678 reports this.", [details], case) == []
    assert grade_answer("PMID 87654321 reports this.", [details], case) != []
    failed = {"error": "No PubMed record for PMID 12345678.", "pmid": "12345678"}
    assert grade_answer("PMID 12345678 reports this.", [failed], case) != []


def test_claims_must_be_credited_to_the_paper():
    """A sentence that cites a PMID must credit the claim to the paper, not state it as fact."""
    case = {"id": "credit", "answer": {"attribute_claims": True}}
    details = [{"pmid": "12345678", "title": "A title", "abstract": "An abstract."}]
    assert grade_answer("PMID 12345678 reports that the variant disrupts splicing.", details, case) == []
    assert grade_answer("According to PMID 12345678, the variant disrupts splicing.", details, case) == []
    errors = grade_answer("The variant disrupts splicing (PMID 12345678).", details, case)
    assert errors == ["credit: answer states PMID 12345678's claim without crediting it"]
    # Sentences without a PMID are not checked.
    assert grade_answer("PMID 12345678 found a splice defect. The variant is rare.", details, case) == []


def test_live_agent_matches_golden_cases():
    """Ask the real agent each golden question several times and grade every answer.

    Needs EVAL_AGENT=1 and a real API key in .env for the MODEL provider. It calls the model and PubMed,
    so the result can vary between runs. EVAL_CASES=id1,id2 limits the cases,
    EVAL_REPEATS (default 3) sets the answers per case, and EVAL_CONCURRENCY (default 4)
    how many run at once. Cases that call PubMed run one at a time, to stay under NCBI's
    rate limit. The result is written to outputs/evals/report.md.
    """
    if os.environ.get("EVAL_AGENT") != "1":
        pytest.skip("Set EVAL_AGENT=1 to ask the real agent the golden questions.")
    from genomic_evidence_agent.config import get_settings

    key_name = "ANTHROPIC_API_KEY" if get_settings().model.startswith("anthropic:") else "OPENAI_API_KEY"
    if os.environ.get(key_name, "") in {"", "test-key"}:
        pytest.skip(f"{key_name} is not set to a real key.")
    wanted = {name.strip() for name in os.environ.get("EVAL_CASES", "").split(",") if name.strip()}
    cases = [case for case in CASES if not wanted or case["id"] in wanted]
    assert cases, f"EVAL_CASES matched no golden case: {sorted(wanted)}"
    repeats = max(1, int(os.environ.get("EVAL_REPEATS", "3")))
    concurrency = max(1, int(os.environ.get("EVAL_CONCURRENCY", "4")))

    started = datetime.now().astimezone()
    results = asyncio.run(_ask_agent(cases, repeats, concurrency))
    path = write_agent_report(results, meta=_run_details(started, len(cases), repeats))
    passed = sum(1 for row in results if row["passed"])
    print(f"\nagent eval: {passed} / {len(results)} passed -> {path}")
    failed = [row for row in results if not row["passed"]]
    assert not failed, path.read_text(encoding="utf-8")


def _run_details(started: datetime, n_cases: int, repeats: int) -> dict[str, str]:
    """When and what was evaluated, so two reports can be compared."""
    from genomic_evidence_agent.config import get_settings, repo_root

    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()[:8]

    def git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=repo_root(), capture_output=True, text=True, timeout=10, check=True
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    commit = git("rev-parse", "--short", "HEAD")
    if commit and git("status", "--porcelain", "--untracked-files=no"):
        commit += " (uncommitted changes)"
    finished = datetime.now().astimezone()
    return {
        "Run started": started.strftime("%Y-%m-%d %H:%M:%S %Z (UTC%z)"),
        "Duration": f"{(finished - started).total_seconds():.0f} s",
        "Model": get_settings().model,
        "Cases": f"{n_cases} of {len(CASES)} ({repeats} answer{'s' if repeats != 1 else ''} per case)",
        "System prompt hash": digest(SYSTEM_PROMPT.encode("utf-8")),
        "Golden cases hash": digest(CASES_PATH.read_bytes()),
        "Git commit": commit or "not available",
    }


async def _ask_agent(cases: list[dict[str, Any]], repeats: int, concurrency: int) -> list[dict[str, Any]]:
    """Ask every case ``repeats`` times and return the results grouped by case, in case order.

    Cases that use no PubMed tool run up to ``concurrency`` at a time. Cases that call
    PubMed run one at a time, since NCBI allows few requests per second without an API key.
    """
    from genomic_evidence_agent.agent.graph import build_evidence_agent

    agent = await build_evidence_agent()
    # Load both tables before the runs start. Tools run in worker threads, and runs that
    # start together would each read the same parquet file into memory at once.
    agent.catalog.query_joined_dataset(variation_id=0)
    agent.catalog.query_scored_vus(variation_id=0)
    tables = asyncio.Semaphore(concurrency)
    pubmed = asyncio.Semaphore(1)

    async def run(case: dict[str, Any]) -> dict[str, Any]:
        lane = pubmed if _PUBMED_TOOLS & set(case["tools"]["required"]) else tables
        async with lane:
            return await _ask_one(agent, case)

    try:
        return await asyncio.gather(*(run(case) for case in cases for _ in range(repeats)))
    finally:
        await agent.aclose()


async def _ask_one(agent: Any, case: dict[str, Any]) -> dict[str, Any]:
    """Ask the case's question and any follow-ups in one new thread, then grade the last answer."""
    from genomic_evidence_agent.api.app import message_text

    config = {
        "configurable": {"thread_id": f"eval-{case['id']}-{uuid.uuid4().hex[:8]}"},
        "recursion_limit": 24,
        # Shown in LangSmith when LANGSMITH_TRACING=true, so eval runs can be filtered by case.
        "run_name": "golden-eval",
        "tags": ["eval", case["id"]],
        "metadata": {"case_id": case["id"], "model": agent.model},
    }
    result: dict[str, Any] = {}
    try:
        for question in [case["question"], *case["followups"]]:
            result = await agent.graph.ainvoke({"messages": [{"role": "user", "content": question}]}, config=config)
    except Exception as exc:  # noqa: BLE001 - a failed run is a failed case
        detail = _SECRET.sub("sk-***", f"{type(exc).__name__}: {exc}")[:300]
        return {"id": case["id"], "passed": False, "errors": [f"{case['id']}: agent failed: {detail}"], "calls": [], "answer": ""}

    # The thread state holds every turn, so the calls include those made for earlier questions.
    messages = result.get("messages") or []
    calls = _tool_calls(messages, message_text)
    answer = message_text(messages[-1].content) if messages else ""
    errors = grade_tools(calls, case)
    outputs, missing = map_agent_outputs(case["calls"], calls, case["id"])
    errors.extend(missing)
    every_output = [call["output"] for call in calls]
    errors.extend(error for error in grade_answer(answer, outputs, case, every_output) if error not in errors)
    return {"id": case["id"], "passed": not errors, "errors": errors, "calls": calls, "answer": answer}


def _tool_calls(messages: list[Any], message_text: Any) -> list[dict[str, Any]]:
    """Each tool call the agent made, with the parsed result the tool returned."""
    results: dict[str, str] = {}
    for message in messages:
        if getattr(message, "type", None) == "tool":
            results[getattr(message, "tool_call_id", "")] = message_text(message.content)
    calls: list[dict[str, Any]] = []
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            calls.append(
                {
                    "tool": call.get("name"),
                    "args": call.get("args") or {},
                    "output": _parse(results.get(call.get("id", ""), "")),
                }
            )
    return calls


def _parse(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _case(case_id: str) -> dict[str, Any]:
    """Look up a golden case by id."""
    return next(case for case in CASES if case["id"] == case_id)


def _execute(case: dict[str, Any], request: pytest.FixtureRequest) -> list[dict[str, Any]]:
    """Run a case's scripted calls against the real tables or a mocked PubMed and return the payloads."""
    catalog = None
    if any(call["tool"].startswith("query_") for call in case["calls"]):
        catalog = request.getfixturevalue("catalog")
    # A case whose evidence expects zero PubMed results gets an empty search.
    empty = any(spec.get("n_results") == 0 for spec in case["evidence"])
    outputs: list[dict[str, Any]] = []
    for call in case["calls"]:
        tool = call["tool"]
        args = {**call["args"], **call.get("optional_args", {})}
        if tool == "query_joined_dataset":
            outputs.append(catalog.query_joined_dataset(**args))
        elif tool == "query_scored_vus":
            outputs.append(catalog.query_scored_vus(**args))
        elif tool in _PUBMED_TOOLS:
            client = _mock_pubmed(empty=empty)
            try:
                if tool == "search_pubmed":
                    outputs.append(search_pubmed(**args, client=client))
                else:
                    outputs.append(get_article_details(str(args["pmid"]), client=client))
            finally:
                client.close()
        else:
            raise AssertionError(f"no executor for {tool}")
    return outputs


def _mock_pubmed(*, empty: bool) -> httpx.Client:
    """Return an HTTP client that answers PubMed search, summary and fetch requests offline.

    With ``empty`` the search finds nothing. Otherwise it finds the ``_MOCK_PMIDS``
    articles, and fetching any PMID returns a short abstract for it.
    """
    def handler(request: httpx.Request) -> httpx.Response:
        """Answer one NCBI E-utilities request by its endpoint."""
        path = request.url.path
        if path.endswith("esearch.fcgi"):
            return httpx.Response(200, json={"esearchresult": {"idlist": [] if empty else list(_MOCK_PMIDS)}})
        if path.endswith("esummary.fcgi"):
            result = {
                pmid: {"title": f"Mock article {pmid}", "source": "Mock J", "pubdate": "2020", "authors": [{"name": "Doe J"}]}
                for pmid in _MOCK_PMIDS
            }
            return httpx.Response(200, json={"result": result})
        pmid = request.url.params.get("id", "")
        xml = (
            "<PubmedArticleSet><PubmedArticle><MedlineCitation><Article>"
            f"<ArticleTitle>Mock article {pmid}</ArticleTitle>"
            "<Abstract><AbstractText>ABCA4 p.Val2050Leu was observed in a retinal dystrophy cohort.</AbstractText></Abstract>"
            "</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"
        )
        return httpx.Response(200, text=xml)

    return httpx.Client(transport=httpx.MockTransport(handler))
