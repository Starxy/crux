"""Bind a structured result statement to the actual run and checked prior work."""

from ..files import digest, encode
from ..models import check_references
from ..storage import RunSpec
from .session import Session


def citations(spec: RunSpec, keys: list[str]) -> list[dict]:
    check_references(keys, spec.inputs.evidence_ids)
    evidence = {e.id: e for e in spec.inputs.evidence}
    items = []
    audit = spec.literature
    for key in keys:
        item = evidence[key]
        record = (audit or {}).get("trace", {}).get(key)
        if (not record or item.verification_status != "claim_verified" or item.polarity != "support"
                or record.get("reviewer_kind") != "human" or record.get("relation") != "support"
                or record.get("verification_status") != "claim_verified" or not record.get("anchors")
                or record.get("access") != "body" or record.get("notices")
                or record.get("claim") != item.claim or record.get("source") != item.source_id
                or record.get("locator") != item.locator):
            raise ValueError(f"{key}: citation needs a human-confirmed supporting passage in the audit")
        group = audit["propositions"].get(record["proposition"])
        if not group or group["outcome"] != "supported" or key not in group["evidence_ids"]:
            raise ValueError(f"{key}: unsupported or conflicted source")
        items.append({"id": key, "claim": item.claim, "source": item.source_id, "locator": item.locator,
                      "scope": record["scope"], "study": record["study"], "title": record["title"],
                      "literature_sha256": audit["manifest_sha256"], "trace_sha256": digest(encode(record))})
    return items


def claim(session: Session, keys: list[str]) -> dict:
    case = session.case
    audit = session.results.get("audit")
    if not audit or audit["issues"] or audit["outcome"] in {"execution_failed", "integrity_failure"}:
        raise ValueError("a completed independent audit without integrity issues is required")
    final = session.results["final"]
    return {
        "version": 1, "experiment_sha256": session.previous, "scope": case.scope,
        "hypothesis": case.plan.hypothesis_id, "backend": case.spec.backend,
        "approval": session.approval["kind"], "data_sha256": case.locked["sha256"],
        "method": {"algorithm": "knn", "aggregation": "unweighted_mean", "features": ["x", "z"],
                   "distance": "squared_euclidean", "baseline_k": case.rules.baseline_k,
                   "control_k": final["control_k"], "candidate_k": final["selected_k"],
                   "commit": case.plan.baseline_commit, "neighbors": case.rules.neighbors},
        "metric": {"name": "mae", "direction": "lower", "seeds": case.plan.seeds,
                   "candidate": final["candidate_mae"], "paired": [
                       {k: row[k] for k in ("space", "k", "seed", "mae", "input_sha256")}
                       for row in session.trials["final"]
                   ]},
        "conclusion": audit, "citations": citations(case.spec, keys),
    }


def check_claim(session: Session, record: dict) -> dict:
    if not isinstance(record, dict) or not isinstance(record.get("citations"), list):
        raise ValueError("invalid claim record")
    refs = record["citations"]
    if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in refs):
        raise ValueError("invalid citation record")
    expected = claim(session, [row["id"] for row in refs])
    if encode(record) != encode(expected):
        raise ValueError("claim, method, citation or metric differs from the audit")
    return expected
