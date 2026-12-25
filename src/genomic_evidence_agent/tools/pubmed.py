"""PubMed search and article details.

NCBI E-utilities supply citation metadata. ``get_article_details`` also returns
the abstract. ``python -m genomic_evidence_agent.mcp`` exposes both functions
over stdio. Neither tool downloads full text.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import date
from typing import Any
from xml.etree import ElementTree

import httpx

logger = logging.getLogger(__name__)

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
TOOL_NAME = "genomic-evidence-agent"
DEFAULT_MAX_RESULTS = 8
MAX_RESULTS = 20
_PMID = re.compile(r"\d{1,9}")
_CREDENTIALS = re.compile(r"\b(api_key|email)=[^&\s'\"]+")
# Retry a request that hit NCBI's rate limit, a server error or a network failure.
RETRY_STATUSES = {429, 500, 502, 503, 504}
RETRY_DELAYS = (1.0, 2.0, 4.0)
MAX_RETRY_AFTER = 10.0
_sleep = time.sleep  # replaced in tests


def _get(http: httpx.Client, url: str, params: dict[str, Any]) -> httpx.Response:
    """GET with retries, then raise for a bad status.

    A 429, a 5xx in ``RETRY_STATUSES`` or a network error is retried after each delay in
    ``RETRY_DELAYS``; a ``Retry-After`` header of a few seconds replaces the delay. Other
    statuses, such as 400, are not retried. After the last attempt the error is raised.
    """
    for delay in (*RETRY_DELAYS, None):
        try:
            response = http.get(url, params=params)
        except httpx.TransportError as exc:
            if delay is None:
                raise
            logger.warning("PubMed request failed (%s); retrying in %.0f s", type(exc).__name__, delay)
        else:
            if response.status_code not in RETRY_STATUSES or delay is None:
                response.raise_for_status()
                return response
            delay = _retry_after(response) or delay
            logger.warning("PubMed returned %s; retrying in %.0f s", response.status_code, delay)
        _sleep(delay)
    raise AssertionError("unreachable")


def redact(text: str) -> str:
    """Hide the NCBI API key and email that httpx error messages carry in the request URL."""
    return _CREDENTIALS.sub(r"\1=***", text)


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds from a numeric ``Retry-After`` header, capped at ``MAX_RETRY_AFTER``."""
    try:
        seconds = float(response.headers.get("Retry-After", ""))
    except ValueError:
        return None
    return min(max(seconds, 0.0), MAX_RETRY_AFTER)


def parse_pubmed_summary(payload: dict[str, Any], pmids: list[str]) -> list[dict[str, Any]]:
    """Turn an esummary JSON payload into a short article list, in PMID order."""
    result = payload.get("result") or {}
    articles: list[dict[str, Any]] = []
    for pmid in pmids:
        item = result.get(str(pmid))
        if not isinstance(item, dict):
            continue
        authors = [
            author.get("name")
            for author in item.get("authors") or []
            if isinstance(author, dict) and author.get("name")
        ]
        doi = None
        for article_id in item.get("articleids") or []:
            if isinstance(article_id, dict) and article_id.get("idtype") == "doi":
                doi = article_id.get("value")
                break
        articles.append(
            {
                "pmid": str(pmid),
                "title": item.get("title"),
                "journal": item.get("source"),
                "pubdate": item.get("pubdate"),
                "authors": authors[:8],
                "doi": doi,
            }
        )
    return articles


def normalize_pmid(pmid: str) -> str | None:
    """Return the first PMID digit group, or None when the text has no PMID."""
    match = _PMID.search(pmid.strip())
    return match.group(0) if match else None


def parse_pubmed_article(xml_text: str, pmid: str) -> dict[str, Any] | None:
    """Turn one PubMed efetch XML record into metadata plus the abstract."""
    root = ElementTree.fromstring(xml_text)
    article = root.find(".//{*}PubmedArticle")
    if article is None:
        return None
    return _article_record(article, pmid)


def parse_pubmed_articles(xml_text: str) -> list[dict[str, Any]]:
    """Turn an efetch XML response holding several records into one dict per article."""
    root = ElementTree.fromstring(xml_text)
    articles = []
    for article in root.findall(".//{*}PubmedArticle"):
        pmid = _text(article.find("{*}MedlineCitation/{*}PMID"))
        if pmid:
            articles.append(_article_record(article, pmid))
    return articles


def _article_record(article: ElementTree.Element, pmid: str) -> dict[str, Any]:
    """Metadata plus the abstract from one PubmedArticle element."""
    authors: list[str] = []
    for author in article.findall(".//{*}AuthorList/{*}Author"):
        collective = _text(author.find("{*}CollectiveName"))
        if collective:
            authors.append(collective)
            continue
        name = " ".join(
            part
            for part in (_text(author.find("{*}LastName")), _text(author.find("{*}ForeName")))
            if part
        )
        if name:
            authors.append(name)
    abstract_parts: list[str] = []
    for node in article.findall(".//{*}Abstract/{*}AbstractText"):
        text = "".join(node.itertext()).strip()
        if not text:
            continue
        label = (node.attrib.get("Label") or "").strip()
        abstract_parts.append(f"{label}: {text}" if label else text)
    doi = None
    for node in article.findall(".//{*}ArticleId"):
        if node.attrib.get("IdType") == "doi" and _text(node):
            doi = _text(node)
            break
    return {
        "pmid": pmid,
        "title": _text(article.find(".//{*}ArticleTitle")),
        "journal": _text(article.find(".//{*}Journal/{*}ISOAbbreviation"))
        or _text(article.find(".//{*}Journal/{*}Title")),
        "pubdate": _pubdate(article.find(".//{*}JournalIssue/{*}PubDate")),
        "authors": authors[:20],
        "doi": doi,
        "abstract": "\n\n".join(abstract_parts) or None,
    }


def get_article_details(
    pmid: str,
    *,
    api_key: str | None = None,
    email: str | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch metadata and the abstract for one PMID. Full text is not fetched."""
    cleaned = normalize_pmid(pmid)
    if not cleaned:
        return {"error": "Provide a PubMed PMID."}
    owns_client = client is None
    http = client or httpx.Client(timeout=30)
    try:
        response = _get(
            http,
            EFETCH_URL,
            {**_ncbi_params(api_key, email), "db": "pubmed", "id": cleaned, "retmode": "xml"},
        )
        try:
            article = parse_pubmed_article(response.text, cleaned)
        except ElementTree.ParseError:
            return {"error": "PubMed returned an unreadable record.", "pmid": cleaned}
    except httpx.HTTPError as exc:
        return {"error": f"PubMed request failed: {redact(str(exc))}", "pmid": cleaned}
    finally:
        if owns_client:
            http.close()
    if article is None:
        return {"error": f"No PubMed record for PMID {cleaned}.", "pmid": cleaned}
    return article


def _ncbi_params(api_key: str | None, email: str | None) -> dict[str, Any]:
    """Common NCBI request parameters: the tool name plus the optional email and API key."""
    params: dict[str, Any] = {"tool": TOOL_NAME}
    if email:
        params["email"] = email
    if api_key:
        params["api_key"] = api_key
    return params


def _text(node: ElementTree.Element | None) -> str | None:
    """Return all text inside an XML node, stripped, or None if it is missing or empty."""
    if node is None:
        return None
    text = "".join(node.itertext()).strip()
    return text or None


def _pubdate(node: ElementTree.Element | None) -> str | None:
    """Build a publication date string from MedlineDate, or from Year, Month, and Day."""
    if node is None:
        return None
    medline = _text(node.find("{*}MedlineDate"))
    if medline:
        return medline
    parts = [_text(node.find(f"{{*}}{name}")) for name in ("Year", "Month", "Day")]
    date = " ".join(part for part in parts if part)
    return date or None


def search_pubmed(
    query: str,
    *,
    max_results: int = DEFAULT_MAX_RESULTS,
    api_key: str | None = None,
    email: str | None = None,
    client: httpx.Client | None = None,
    include_preprints: bool = False,
) -> dict[str, Any]:
    """Search PubMed and return article metadata. Full text is not fetched.

    Preprints are excluded unless ``include_preprints`` is set. The returned ``query``
    is the caller's text, without the preprint filter.
    """
    text = query.strip()
    if not text:
        return {"error": "Provide a PubMed query."}
    term = text if include_preprints else f"({text}) NOT preprint[pt]"
    retmax = max(1, min(int(max_results), MAX_RESULTS))
    common = {**_ncbi_params(api_key, email), "retmode": "json"}

    owns_client = client is None
    http = client or httpx.Client(timeout=30)
    try:
        search = _get(
            http,
            ESEARCH_URL,
            {**common, "db": "pubmed", "term": term, "retmax": retmax, "sort": "relevance"},
        )
        id_list = [str(pmid) for pmid in search.json().get("esearchresult", {}).get("idlist", [])]
        if not id_list:
            return {"query": text, "n_results": 0, "articles": []}
        summary = _get(
            http,
            ESUMMARY_URL,
            {**common, "db": "pubmed", "id": ",".join(id_list)},
        )
        articles = parse_pubmed_summary(summary.json(), id_list)
    except httpx.HTTPError as exc:
        return {"error": f"PubMed request failed: {redact(str(exc))}", "query": text}
    finally:
        if owns_client:
            http.close()
    return {"query": text, "n_results": len(articles), "articles": articles}


# Batch helpers for scripts (such as the weekly article search). The agent's tools above
# stay capped at MAX_RESULTS; these are not exposed to the model.
BATCH_MAX_RESULTS = 500
_FETCH_CHUNK = 200


def find_pmids_added(
    query: str,
    start: date,
    end: date,
    *,
    max_results: int = BATCH_MAX_RESULTS,
    api_key: str | None = None,
    email: str | None = None,
    client: httpx.Client | None = None,
    include_preprints: bool = False,
) -> tuple[list[str], int]:
    """PMIDs matching ``query`` that were added to PubMed between ``start`` and ``end``, inclusive.

    Uses the Entrez date (``edat``), the day a record entered PubMed. The publication
    date can lie in the past or the future, so it would miss or repeat records between
    runs. Returns the PMIDs, newest first, and the total count, which is larger than the
    list when ``max_results`` cut it short. HTTP errors are raised.
    """
    term = query.strip() if include_preprints else f"({query.strip()}) NOT preprint[pt]"
    params = {
        **_ncbi_params(api_key, email),
        "db": "pubmed",
        "term": term,
        "retmode": "json",
        "retmax": max(1, min(int(max_results), BATCH_MAX_RESULTS)),
        "sort": "pub_date",
        "datetype": "edat",
        "mindate": start.strftime("%Y/%m/%d"),
        "maxdate": end.strftime("%Y/%m/%d"),
    }
    owns_client = client is None
    http = client or httpx.Client(timeout=30)
    try:
        result = _get(http, ESEARCH_URL, params).json().get("esearchresult", {})
    finally:
        if owns_client:
            http.close()
    pmids = [str(pmid) for pmid in result.get("idlist", [])]
    return pmids, int(result.get("count", len(pmids)))


def fetch_articles(
    pmids: list[str],
    *,
    api_key: str | None = None,
    email: str | None = None,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    """Metadata and abstracts for many PMIDs, fetched 200 per request, in the order given.

    PMIDs that PubMed returns no record for are left out. HTTP errors are raised.
    """
    owns_client = client is None
    http = client or httpx.Client(timeout=60)
    found: dict[str, dict[str, Any]] = {}
    try:
        for i in range(0, len(pmids), _FETCH_CHUNK):
            chunk = pmids[i : i + _FETCH_CHUNK]
            response = _get(
                http,
                EFETCH_URL,
                {**_ncbi_params(api_key, email), "db": "pubmed", "id": ",".join(chunk), "retmode": "xml"},
            )
            for article in parse_pubmed_articles(response.text):
                found[article["pmid"]] = article
    finally:
        if owns_client:
            http.close()
    return [found[pmid] for pmid in pmids if pmid in found]
