"""Shared, offline data checks for the two optional Crux commands."""

import hashlib
import json
import math
import re
import sys
from pathlib import Path

TASK_LIMIT = 96 * 1024
ANSWER_LIMIT = 128 * 1024
CANDIDATE = "mechanism rival prediction method baseline controls metric falsifier risk nearest"
ASSESSMENTS = {
    "citation_review": ("supports", "contradicts", "mixed", "insufficient", "abstain"),
    "method_review": ("pass", "revise", "reject", "insufficient", "abstain"),
    "feedback_review": ("resolved", "partial", "unresolved", "insufficient", "abstain"),
}


class Invalid(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Invalid(message)


def fields(value, names, label):
    require(isinstance(value, dict), f"{label} must be an object")
    expected = set(names.split())
    require(expected <= value.keys(), f"{label} missing {sorted(expected - value.keys())}")
    require(value.keys() == expected, f"unexpected fields in {label}")


def string(value, label):
    require(isinstance(value, str) and value.strip() and "\x00" not in value,
            f"{label} must be nonempty text")
    return value


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value),
            "invalid identifier")
    return value


def rows(value, label, *, allow_empty=False):
    require(isinstance(value, list) and (allow_empty or value), f"invalid list for {label}")
    return value


def unique(values, label):
    require(len(set(values)) == len(values), f"duplicate {label}")
    return values


def texts(values, label, *, allow_empty=False):
    rows(values, label, allow_empty=allow_empty)
    return unique([string(v, label) for v in values], label)


def index(items, keys, label, *, allow_empty=False):
    by_id = {}
    for item in rows(items, label, allow_empty=allow_empty):
        fields(item, "id " + keys, label)
        key = identifier(item["id"])
        require(key not in by_id, f"duplicate {label} id {key}")
        by_id[key] = item
    return by_id


def _object(pairs):
    require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
    return dict(pairs)


def _number(token):
    value = float(token)
    require(math.isfinite(value), "invalid numeric value")
    return value


def parse(data):
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8-sig")
        value = json.loads(data, object_pairs_hook=_object,
                           parse_constant=_number, parse_float=_number)
        compact(value).encode("utf-8")  # Reject unpaired surrogate escapes.
        return value
    except (RecursionError, ValueError, OverflowError) as exc:
        raise Invalid("expected a single UTF-8 JSON value with unique keys") from exc


def read(path, limit=4 * 1024 * 1024):
    with Path(path).open("rb") as f:
        data = f.read(limit + 1)
    require(len(data) <= limit, f"JSON exceeds {limit} bytes")
    return parse(data)


def compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(compact(value).encode("utf-8")).hexdigest()


def write(path, value):
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def run(main):
    try:
        result = main()
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (Invalid, OSError) as exc:
        print(f"Crux: {exc}", file=sys.stderr)
        sys.exit(2)


def validate_task(task):
    require(isinstance(task, dict), "expected task object")
    comparison = task.get("kind") == "comparison"
    common = "task_id input_version kind question criteria scope may_delegate materials"
    fields(task, common + (" candidates" if comparison else " claims"), "task")
    identifier(task["task_id"])
    identifier(task["input_version"])
    string(task["question"], "question")
    texts(task["criteria"], "criteria")
    require(task["scope"] == "provided_material_only" and task["may_delegate"] is False,
            "only supplied material without delegation is allowed")
    materials = index(task["materials"], "locator text", "material", allow_empty=comparison)
    for item in materials.values():
        string(item["text"], "material text")
        string(item["locator"], "material locator")
    if comparison:
        fields(task["candidates"], "A B", "candidates")
        for candidate in task["candidates"].values():
            fields(candidate, CANDIDATE, "anonymous candidate")
            for key, value in candidate.items():
                string(value, key)
        require(task["candidates"]["A"] != task["candidates"]["B"], "identical candidates")
    else:
        require(string(task["kind"], "kind") in ASSESSMENTS, "unsupported review kind")
        for claim in index(task["claims"], "text", "claim").values():
            string(claim["text"], "claim text")
    require(len(compact(task).encode("utf-8")) <= TASK_LIMIT, "task too large")
    return task


def _record(**properties):
    return {"type": "object", "additionalProperties": False,
            "properties": properties, "required": list(properties)}


def _array(item):
    return {"type": "array", "items": item}


def _enum(*values):
    return {"type": "string", "enum": list(values)}


def schema(task):
    """Conservative schema subset shared by Codex, Antigravity and local checks."""
    base = {"task_id": _enum(task["task_id"]), "input_version": _enum(task["input_version"])}
    text = {"type": "string"}
    if task["kind"] == "comparison":
        item = _record(criterion=_enum(*task["criteria"]), A=text, B=text)
        return _record(**base, choice=_enum("A", "B", "tie", "abstain"),
                       comparison=_array(item), rationale=text, would_reverse=text,
                       unresolved=_array(text))
    item = _record(claim_id=_enum(*(c["id"] for c in task["claims"])),
                   material_id=_enum(*(m["id"] for m in task["materials"])),
                   locator=text, excerpt=text, objection=text, suggested_check=text)
    return _record(**base, assessment=_enum(*ASSESSMENTS[task["kind"]]),
                   findings=_array(item), unresolved=_array(text))


def _conform(value, rule, label):
    if rule["type"] == "object":
        fields(value, " ".join(rule["required"]), label)
        for key, child in rule["properties"].items():
            _conform(value[key], child, key)
    elif rule["type"] == "array":
        for child in rows(value, label, allow_empty=True):
            _conform(child, rule["items"], label)
    else:
        string(value, label)
        require("enum" not in rule or value in rule["enum"], f"unexpected {label}")


def validate_answer(task, answer):
    _conform(answer, schema(task), "answer")
    require(len(compact(answer).encode("utf-8")) <= ANSWER_LIMIT, "answer too large")
    if task["kind"] == "comparison":
        verdict = answer["choice"]
        criteria = unique([r["criterion"] for r in answer["comparison"]], "criterion")
        if verdict != "abstain":
            require(set(criteria) == set(task["criteria"]), "missing comparison criteria")
    else:
        verdict = answer["assessment"]
        materials = {m["id"]: m for m in task["materials"]}
        for finding in answer["findings"]:
            m = materials[finding["material_id"]]
            require(finding["locator"] == m["locator"] and finding["excerpt"] in m["text"],
                    "excerpt or locator does not match supplied material")
        if verdict not in ("abstain", "insufficient"):
            require({f["claim_id"] for f in answer["findings"]} == {c["id"] for c in task["claims"]},
                    "a claim has no finding")
    if verdict in ("abstain", "insufficient"):
        require(answer["unresolved"], "give a reason for insufficient evidence")
    return verdict
