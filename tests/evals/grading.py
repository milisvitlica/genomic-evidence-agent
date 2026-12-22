"""Grade golden cases: retrieved evidence, tool choice, and answer fidelity."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

CASES_PATH = Path(__file__).with_name("golden_cases.csv")
RULES_PATH = Path(__file__).with_name("prompt_rules.txt")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PMID = re.compile(r"\b\d{5,9}\b")
_INCOMPLETE = ("incomplete", "not all", "only the first", "of them", "partial", "first 25", "truncated", "out of a total", "limited to", "more pathogenic", "more variants")
_NUMBER_TOLERANCE = 0.01
# A sentence that cites a PMID must use one of these to credit the claim to the paper.
_CREDIT = (
    "report", "found", "find", "show", "describe", "according to", "suggest",
    "conclude", "observe", "identifie", "demonstrate",
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def write_agent_report(
    results: list[dict[str, Any]],
    path: Path | None = None,
    meta: dict[str, str] | None = None,
) -> Path:
    """Write ``n_passed / n_total`` answers and the run details, then a case table and the answers.

    ``results`` holds one row per answer. A case asked several times has several rows with
    the same ``id``. The table gives each case's pass count and every problem with the
    number of runs it appeared in. Under each case the report shows every failing answer,
    or the first answer when all runs passed.
    """
    from genomic_evidence_agent.config import repo_root

    destination = path or (repo_root() / "outputs" / "evals" / "report.md")
    destination.parent.mkdir(parents=True, exist_ok=True)
    by_case: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        by_case.setdefault(row["id"], []).append(row)
    passed = sum(1 for row in results if row["passed"])
    steady = sum(1 for runs in by_case.values() if all(run["passed"] for run in runs))
    lines = [
        "# Agent eval",
        "",
        f"{passed} / {len(results)} passed",
        "",
        f"Cases that passed every run: {steady} / {len(by_case)}",
        "",
    ]
    lines.extend(f"- {label}: {value}" for label, value in (meta or {}).items())
    if meta:
        lines.append("")
    lines += [
        "| Case | Runs passed | Tools the agent called (first run) | Problems (runs) |",
        "| --- | --- | --- | --- |",
    ]
    for case_id, runs in by_case.items():
        used = ", ".join(_describe_call(call) for call in runs[0]["calls"]) or "none"
        counts: dict[str, int] = {}
        for run in runs:
            for error in dict.fromkeys(run["errors"]):
                counts[error] = counts.get(error, 0) + 1
        problems = "; ".join(f"{error} ({count}/{len(runs)})" for error, count in counts.items()).replace("|", "/")
        ok = sum(1 for run in runs if run["passed"])
        lines.append(f"| {case_id} | {ok}/{len(runs)} | {used} | {problems} |".replace("||", "| |"))
    lines.append("")
    for case_id, runs in by_case.items():
        lines.extend([f"## {case_id}", ""])
        failed = [(number, run) for number, run in enumerate(runs, start=1) if not run["passed"]]
        for number, run in failed or [(1, runs[0])]:
            status = "fail" if not run["passed"] else "pass"
            if len(runs) > 1:
                lines.extend([f"### Run {number} ({status})", ""])
            lines.extend([run["answer"] or "(no answer)", ""])
    destination.write_text("\n".join(lines), encoding="utf-8")
    return destination


def _describe_call(call: dict[str, Any]) -> str:
    args = " ".join(f"{key}={value}" for key, value in (call.get("args") or {}).items())
    return f"{call.get('tool')} {args}".strip().replace("|", "/")


def load_golden() -> dict[str, Any]:
    """Load the golden sheet.

    One row per case. Lists inside a cell are separated by ``;``. A call is
    ``tool key=value``. A key ending in ``?`` (``limit?=1``) is used when the call
    is run offline but is not required of the live agent. Evidence for that call
    starts with its index: ``0 n_matches=1 gene=ABCA4 Name="a name with spaces"``.
    ``all.gene`` applies to every returned row, ``close.y_proba`` allows a small
    numeric gap, and ``from_data=yes`` compares the result with the parquet tables
    read directly, so a retrained model does not need the row edited.
    ``followups`` holds later questions asked in the same thread; the answer to the
    last one is graded. A ``must_mention`` item with ``|`` is met by any of its phrases.
    ``attribute_claims=yes`` requires every sentence that cites a known PMID to credit
    the claim to the paper ("PMID 123 reports …") rather than state it as fact.
    """
    rules = [line.strip() for line in RULES_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    with CASES_PATH.open(encoding="utf-8", newline="") as handle:
        cases = [_case_from_row(row) for row in csv.DictReader(handle)]
    return {"prompt_must_include": rules, "cases": cases}


def _case_from_row(row: dict[str, str]) -> dict[str, Any]:
    """Turn one CSV row of the golden sheet into a case dict."""
    calls = [_call(part) for part in _split_semi(row["calls"])]
    tools: dict[str, Any] = {"required": _split_semi(row["required_tools"])}
    if row["required_args"].strip():
        tools["required_args"] = [_required_args(part) for part in _split_semi(row["required_args"])]
    case: dict[str, Any] = {
        "id": row["id"].strip(),
        "question": row["question"].strip(),
        "followups": _split_semi(row.get("followups") or ""),
        "tools": tools,
        "calls": calls,
        "evidence": [_evidence(part) for part in _split_semi(row["evidence"])],
        "answer": _answer(row),
        "reference_answer": row["reference_answer"].strip(),
        "unfaithful_answer": row["unfaithful_answer"].strip(),
    }
    return case


def _answer(row: dict[str, str]) -> dict[str, Any]:
    """Build the answer criteria (citations, phrases, flags) from a CSV row."""
    answer: dict[str, Any] = {}
    cites: dict[int, dict[str, list[str]]] = {}
    for part in _split_semi(row["cite_fields"]):
        call, fields = _cite(part)
        cites.setdefault(call, {})["record_fields"] = fields
    for part in _split_semi(row["cite_numbers"]):
        call, fields = _cite(part)
        cites.setdefault(call, {})["numbers"] = fields
    if cites:
        answer["cite"] = [{"call": call, **fields} for call, fields in sorted(cites.items())]
    mentions = _split_semi(row["must_mention"])
    if mentions:
        answer["must_mention"] = mentions
    forbidden = _split_semi(row["must_not_mention"])
    if forbidden:
        answer["must_not_mention"] = forbidden
    empty = [_empty_call(part) for part in _split_semi(row["empty_calls"])]
    if empty:
        answer["empty_calls"] = empty
    if row["say_incomplete"].strip().lower() in {"yes", "true", "1"}:
        answer["say_incomplete"] = True
    if row["forbid_pmid"].strip().lower() in {"yes", "true", "1"}:
        answer["forbid_pmid"] = True
    if (row.get("cite_pmid") or "").strip().lower() in {"yes", "true", "1"}:
        answer["cite_pmid"] = True
    if (row.get("attribute_claims") or "").strip().lower() in {"yes", "true", "1"}:
        answer["attribute_claims"] = True
    if row["format_call"].strip():
        answer["format_call"] = int(row["format_call"])
    return answer


def _call(text: str) -> dict[str, Any]:
    """Parse ``tool key=value key?=value ...`` into ``{tool, args, optional_args}``."""
    tool, args = _tool_and_args(text)
    optional = {key[:-1]: value for key, value in args.items() if key.endswith("?")}
    required = {key: value for key, value in args.items() if not key.endswith("?")}
    return {"tool": tool, "args": required, "optional_args": optional}


def _required_args(text: str) -> dict[str, Any]:
    """Parse ``tool key=value ...`` into a required-argument rule ``{tool, match}``."""
    tool, args = _tool_and_args(text)
    return {"tool": tool, "match": args}


def _tool_and_args(text: str) -> tuple[str, dict[str, Any]]:
    """Split ``tool key=value ...`` into the tool name and a dict of typed arguments."""
    tokens = _tokens(text)
    args = {}
    for token in tokens[1:]:
        key, value = token.split("=", 1)
        args[key] = _typed(value)
    return tokens[0], args


def _evidence(text: str) -> dict[str, Any]:
    """Parse ``0 n_matches=1 gene=ABCA4 ...`` into an evidence spec for one call."""
    tokens = _tokens(text)
    spec: dict[str, Any] = {"call": int(tokens[0])}
    record: dict[str, Any] = {}
    all_records: dict[str, Any] = {}
    close_numbers: dict[str, float] = {}
    for token in tokens[1:]:
        key, raw = token.split("=", 1)
        value = _typed(raw)
        if key.startswith("all."):
            all_records[key.removeprefix("all.")] = value
        elif key.startswith("close."):
            close_numbers[key.removeprefix("close.")] = float(value)
        elif key in {"n_matches", "min_n_matches", "returned", "n_results"}:
            spec[key] = value
        elif key == "from_data":
            spec["from_data"] = str(value).lower() in {"yes", "true", "1"}
        else:
            record[key] = value
    if record:
        spec["record"] = record
    if all_records:
        spec["all_records"] = all_records
    if close_numbers:
        spec["close_numbers"] = close_numbers
    return spec


def _cite(text: str) -> tuple[int, list[str]]:
    """Parse ``call:field field`` into the call index and a list of field names."""
    call, fields = text.split(":", 1)
    return int(call), fields.split()


def _empty_call(text: str) -> dict[str, Any]:
    """Parse ``call=phrase|phrase`` into the phrases that must appear when that call returned nothing."""
    call, phrases = text.split("=", 1)
    return {"call": int(call), "phrases": [phrase.strip() for phrase in phrases.split("|") if phrase.strip()]}


def _split_semi(text: str) -> list[str]:
    """Split on ``;`` but not inside double quotes."""
    parts: list[str] = []
    current: list[str] = []
    quoted = False
    for char in text:
        if char == '"':
            quoted = not quoted
            current.append(char)
        elif char == ";" and not quoted:
            part = "".join(current).strip()
            if part:
                parts.append(part)
            current = []
        else:
            current.append(char)
    part = "".join(current).strip()
    if part:
        parts.append(part)
    return parts


def _tokens(text: str) -> list[str]:
    """Split on whitespace but not inside double quotes. The quotes are removed."""
    tokens: list[str] = []
    current: list[str] = []
    quoted = False
    for char in text:
        if char == '"':
            quoted = not quoted
            continue
        if char.isspace() and not quoted:
            if current:
                tokens.append("".join(current))
                current = []
            continue
        current.append(char)
    if quoted:
        raise ValueError(f"Unclosed quote in {text!r}")
    if current:
        tokens.append("".join(current))
    return tokens


def _typed(raw: str) -> Any:
    """Convert a string to an int or float when it looks like a number."""
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if re.fullmatch(r"-?\d+\.\d+", raw):
        return float(raw)
    return raw


def grade_evidence(
    outputs: list[dict[str, Any]],
    case: dict[str, Any],
    tables: dict[str, Any] | None = None,
) -> list[str]:
    """Check tool payloads against the evidence fields the case requires.

    ``tables`` maps ``joined`` and ``vus`` to the parquet tables as DataFrames. It is
    needed only by evidence marked ``from_data=yes``.
    """
    errors: list[str] = []
    for spec in case.get("evidence") or []:
        payload = outputs[spec["call"]]
        if spec.get("from_data"):
            if tables is None:
                raise ValueError(f"{case['id']}: from_data evidence needs the tables")
            errors.extend(_compare_with_data(payload, case["calls"][spec["call"]], tables, case["id"]))
        if "n_matches" in spec and payload.get("n_matches") != spec["n_matches"]:
            errors.append(f"{case['id']} call {spec['call']}: n_matches {payload.get('n_matches')} != {spec['n_matches']}")
        if "min_n_matches" in spec and int(payload.get("n_matches") or 0) < spec["min_n_matches"]:
            errors.append(f"{case['id']} call {spec['call']}: n_matches {payload.get('n_matches')} < {spec['min_n_matches']}")
        if "returned" in spec and payload.get("returned") != spec["returned"]:
            errors.append(f"{case['id']} call {spec['call']}: returned {payload.get('returned')} != {spec['returned']}")
        if "n_results" in spec and payload.get("n_results") != spec["n_results"]:
            errors.append(f"{case['id']} call {spec['call']}: n_results {payload.get('n_results')} != {spec['n_results']}")
        record = (payload.get("records") or [None])[0] or {}
        for field, expected in (spec.get("record") or {}).items():
            if record.get(field) != expected:
                errors.append(f"{case['id']} call {spec['call']}: {field} {record.get(field)!r} != {expected!r}")
        for field, expected in (spec.get("all_records") or {}).items():
            rows = payload.get("records") or []
            if not rows or any(row.get(field) != expected for row in rows):
                errors.append(f"{case['id']} call {spec['call']}: a row does not have {field}={expected!r}")
        for field, expected in (spec.get("close_numbers") or {}).items():
            actual = record.get(field)
            if actual is None or abs(float(actual) - float(expected)) > _NUMBER_TOLERANCE:
                errors.append(f"{case['id']} call {spec['call']}: {field} {actual} is not near {expected}")
    return errors


# Fields compared between the tool's first row and the table's first row.
_DATA_FIELDS = {
    "query_scored_vus": ("VariationID", "gene", "Name", "pred_label", "y_proba", "threshold"),
    "query_joined_dataset": ("VariationID", "gene", "Name", "label", "ClinicalSignificance"),
}


def expected_rows(tool: str, args: dict[str, Any], tables: dict[str, Any]) -> Any:
    """Filter the raw table the way the tool should, as a check that does not use the tool's code.

    Identity filters: ``variation_id`` exact, ``gene`` case-insensitive, ``variant_name``
    exact (case-insensitive) or else a substring. The scored VUS table is sorted by
    ``y_proba`` descending. Both keep one row per VariationID.
    """
    import pandas as pd

    frame = tables["vus" if tool == "query_scored_vus" else "joined"]
    if args.get("variation_id") is not None:
        frame = frame.loc[pd.to_numeric(frame["VariationID"], errors="coerce") == int(args["variation_id"])]
    if args.get("gene"):
        frame = frame.loc[frame["gene"].astype("string").str.upper() == str(args["gene"]).strip().upper()]
    if args.get("variant_name"):
        needle = str(args["variant_name"]).strip()
        names = frame["Name"].astype("string")
        exact = frame.loc[names.str.casefold() == needle.casefold()]
        frame = exact if not exact.empty else frame.loc[names.str.contains(needle, case=False, regex=False, na=False)]
    label_field = "pred_label" if tool == "query_scored_vus" else "label"
    if args.get(label_field):
        frame = frame.loc[frame[label_field].astype("string").str.lower() == str(args[label_field]).lower()]
    if tool == "query_scored_vus":
        if args.get("min_proba") is not None:
            frame = frame.loc[pd.to_numeric(frame["y_proba"], errors="coerce") >= float(args["min_proba"])]
        frame = frame.sort_values("y_proba", ascending=False, kind="mergesort")
    has_id = pd.to_numeric(frame["VariationID"], errors="coerce").notna()
    return pd.concat([frame.loc[has_id].drop_duplicates("VariationID"), frame.loc[~has_id]])


def _compare_with_data(
    payload: dict[str, Any], call: dict[str, Any], tables: dict[str, Any], case_id: str
) -> list[str]:
    """Check the tool's match count and first row against the table read directly."""
    args = {**call["args"], **call.get("optional_args", {})}
    rows = expected_rows(call["tool"], args, tables)
    errors: list[str] = []
    if payload.get("n_matches") != len(rows):
        errors.append(f"{case_id} {call['tool']}: n_matches {payload.get('n_matches')} != table {len(rows)}")
    if rows.empty:
        return errors
    record = (payload.get("records") or [{}])[0]
    expected = rows.iloc[0]
    for field in _DATA_FIELDS[call["tool"]]:
        if field not in expected.index:
            continue
        want, got = expected[field], record.get(field)
        if isinstance(want, float) or field in {"y_proba", "threshold"}:
            same = got is not None and abs(float(got) - float(want)) <= 1e-9
        else:
            same = str(got) == str(want)
        if not same:
            errors.append(f"{case_id} {call['tool']}: {field} {got!r} != table {want!r}")
    return errors


def grade_tools(calls: list[dict[str, Any]], case: dict[str, Any]) -> list[str]:
    """Check that the required tools were called and the required arguments appeared."""
    errors: list[str] = []
    rules = case.get("tools") or {}
    names = [call.get("tool") or call.get("name") for call in calls]
    for required in rules.get("required") or []:
        if required not in names:
            errors.append(f"{case['id']}: missing tool {required}")
    for forbidden in rules.get("forbidden") or []:
        if forbidden in names:
            errors.append(f"{case['id']}: unexpected tool {forbidden}")
    for spec in rules.get("required_args") or []:
        if not any(_args_match(call, spec) for call in calls):
            errors.append(f"{case['id']}: no {spec['tool']} call matched {spec['match']}")
    return errors


def grade_answer(
    answer: str,
    outputs: list[dict[str, Any]],
    case: dict[str, Any],
    other_outputs: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Check that the answer reports the retrieved evidence and does not invent the rest.

    ``outputs`` are the payloads lined up with the case's scripted calls. ``other_outputs``
    are every payload the agent saw; a PMID that appears in any of them counts as known.
    """
    errors: list[str] = []
    rules = case.get("answer") or {}
    text = answer.lower()
    for phrase in rules.get("must_mention") or []:
        options = [option.strip().lower() for option in phrase.split("|") if option.strip()]
        if not any(option in text for option in options):
            errors.append(f"{case['id']}: answer omits {phrase!r}")
    for phrase in rules.get("must_not_mention") or []:
        if phrase.lower() in text:
            errors.append(f"{case['id']}: answer includes {phrase!r}")
    for cite in rules.get("cite") or []:
        payload = outputs[cite["call"]]
        # A table query cites its first row; a single article cites the payload itself.
        record = (payload.get("records") or [payload if "records" not in payload else {}])[0]
        for field in cite.get("record_fields") or []:
            value = record.get(field)
            if value is None or str(value).lower() not in text:
                errors.append(f"{case['id']}: answer omits {field} {value!r}")
        for field in cite.get("numbers") or []:
            value = record.get(field)
            if value is None or not _mentions_number(answer, float(value)):
                errors.append(f"{case['id']}: answer omits {field} near {value}")
    for empty in rules.get("empty_calls") or []:
        payload = outputs[empty["call"]]
        count = payload.get("n_matches", payload.get("n_results"))
        if count != 0:
            errors.append(f"{case['id']}: call {empty['call']} was not empty")
            continue
        if not any(phrase.lower() in text for phrase in empty.get("phrases") or []):
            errors.append(f"{case['id']}: answer does not say call {empty['call']} was empty")
    if rules.get("say_incomplete") and not _says_incomplete(answer, outputs):
        errors.append(f"{case['id']}: answer does not say the page is incomplete")
    known = _known_pmids([*outputs, *(other_outputs or [])])
    if rules.get("forbid_pmid"):
        invented = _pmid_tokens(answer) - known
        if invented:
            errors.append(f"{case['id']}: answer cites PMID {sorted(invented)} not in the evidence")
    if rules.get("cite_pmid") and not _pmid_tokens(answer) & known:
        errors.append(f"{case['id']}: answer cites no PMID from the evidence")
    if rules.get("attribute_claims"):
        for pmid in sorted(_uncredited_pmids(answer, known)):
            errors.append(f"{case['id']}: answer states PMID {pmid}'s claim without crediting it")
    return errors


def _uncredited_pmids(answer: str, known: set[str]) -> set[str]:
    """Return known PMIDs cited in a sentence that has no wording crediting the paper."""
    uncredited: set[str] = set()
    for sentence in _SENTENCE.split(answer):
        cited = _pmid_tokens(sentence) & known
        if cited and not any(word in sentence.lower() for word in _CREDIT):
            uncredited |= cited
    return uncredited


def render_answer(template: str, outputs: list[dict[str, Any]], case: dict[str, Any]) -> str:
    """Fill a reference answer from the call the answer criteria name (``format_call``, default 0).

    Placeholders can name the payload's counts (``{n_matches}``, ``{returned}``,
    ``{n_results}``), a field of its first record (``{VariationID}``, ``{y_proba:.3f}``),
    a field of its first article (``{pmid}``), or a field of a single-article payload.
    """
    call = (case.get("answer") or {}).get("format_call", 0)
    payload = outputs[call] if outputs else {}
    values: dict[str, Any] = {key: value for key, value in payload.items() if not isinstance(value, (list, dict))}
    values.update((payload.get("articles") or [{}])[0])
    values.update((payload.get("records") or [{}])[0])
    for key in ("n_matches", "returned", "n_results"):
        values.setdefault(key, "")
    return template.format(**values)


def map_agent_outputs(
    scripted_calls: list[dict[str, Any]],
    actual_calls: list[dict[str, Any]],
    case_id: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Line the agent's real tool results up with the case's scripted call numbers.

    Each scripted call is matched to the agent's call with the same tool and
    arguments (extra arguments such as a larger limit are allowed). When several
    match, the last one wins. A scripted call the agent never made gets an empty
    payload and an error.
    """
    outputs: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, scripted in enumerate(scripted_calls):
        spec = {"tool": scripted["tool"], "match": scripted["args"]}
        matches = [call for call in actual_calls if _args_match(call, spec)]
        if matches:
            outputs.append(matches[-1].get("output") or {})
        else:
            outputs.append({})
            wanted = " ".join(f"{key}={value}" for key, value in scripted["args"].items())
            errors.append(f"{case_id}: agent never called {scripted['tool']} {wanted}".rstrip())
    return outputs, errors


def _args_match(call: dict[str, Any], spec: dict[str, Any]) -> bool:
    """Return True if the call uses the rule's tool and every required argument matches."""
    if (call.get("tool") or call.get("name")) != spec["tool"]:
        return False
    args = call.get("args") or {}
    for key, expected in spec["match"].items():
        if key not in args:
            return False
        actual = args[key]
        if isinstance(expected, str) and isinstance(actual, str):
            if actual.casefold() != expected.casefold():
                return False
        elif isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
            if float(actual) != float(expected):
                return False
        elif actual != expected:
            return False
    return True


def _mentions_number(text: str, value: float) -> bool:
    """Return True if the text contains a number within tolerance of ``value``."""
    return any(abs(float(match.group()) - value) <= _NUMBER_TOLERANCE for match in _NUMBER.finditer(text))


def _says_incomplete(answer: str, outputs: list[dict[str, Any]]) -> bool:
    """Return True if nothing was paged, or the answer says more rows exist (or gives "shown of total")."""
    text = answer.lower()
    paged = [payload for payload in outputs if int(payload.get("n_matches") or 0) > int(payload.get("returned") or 0)]
    if not paged:
        return True
    if any(phrase in text for phrase in _INCOMPLETE):
        return True
    # Giving the total next to the number shown ("25 of 651") also says the list is incomplete.
    return any(str(p["n_matches"]) in answer and str(p["returned"]) in answer for p in paged)


def _pmid_tokens(answer: str) -> set[str]:
    """Return every PMID-looking number in the answer."""
    return set(_PMID.findall(answer))


def _known_pmids(outputs: list[dict[str, Any]]) -> set[str]:
    """Return every PMID in the tool outputs: search results and fetched articles."""
    found: set[str] = set()
    for payload in outputs:
        if payload.get("pmid") and not payload.get("error"):
            found.add(str(payload["pmid"]))
        for article in payload.get("articles") or []:
            pmid = article.get("pmid")
            if pmid:
                found.add(str(pmid))
    return found
