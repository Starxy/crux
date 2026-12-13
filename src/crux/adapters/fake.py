"""Deterministic fixtures. These outputs have no scientific evidentiary value."""

from pathlib import Path

from ..files import encode
from .base import Request, Response


class FakeAdapter:
    name = "fake"
    version = "fixture-1"

    async def invoke(self, request: Request, *, workdir: Path) -> Response:
        ids = [item["id"] for item in request.data["evidence"]]
        if request.kind in {"generate", "baseline", "evolve"}:
            proposals = []
            for index in range(request.data["count"]):
                label = f"{request.id}/{index + 1}"
                proposals.append({
                    "statement": f"模拟候选 {label}，待检验",
                    "mechanism": f"模拟机制 {label}，视角 {request.role}",
                    "assumptions": ["样例中的比较条件可固定"],
                    "competing_explanations": ["变化也可能来自测量噪声"],
                    "supporting_evidence": ids[:1], "contradicting_evidence": [],
                    "testable_predictions": ["在相同条件下重复观察方向一致"],
                    "falsification_conditions": ["在固定对照下差异消失"],
                })
            result = {"proposals": proposals}
            if "advice" in request.data:
                result["responses"] = [
                    {"advice_id": row["id"], "decision": "defer", "rationale": "模拟流程，待复查"}
                    for row in request.data["advice"]
                ]
            return Response(encode(result))
        if request.kind == "meta":
            return Response(encode({"advice": [{
                "issue": "模拟审查需要复核", "sources": list(request.data["records"])[:2],
                "action": "分别给出机制和反证", "recheck": "检查是否能区分竞争解释",
            }]}))
        if request.kind == "proximity":
            keys = sorted(request.data["targets"])
            return Response(encode({"links": [
                {"source": key, "neighbor": keys[(keys.index(key) + 1) % len(keys)],
                 "relation": "uncertain", "mechanism": "模拟机制", "observation": "待独立复查"}
                for key in request.data["fresh"]
            ]}))
        if request.kind in {"challenge", "reply"}:
            return Response(encode({"arguments": [
                {"candidate": label, "argument": f"模拟 {request.kind}，缺少实测依据",
                 "observation": "需独立测量", "evidence_ids": ids[:1]} for label in ("A", "B")
            ]}))
        if request.kind == "pairwise":
            return Response(encode({"judgment": {
                "candidate_a": "A", "candidate_b": "B", "winner": "a",
                "rationale": "模拟裁决，固定选择首项以检测换位分歧",
                "evidence_ids": ids[:1], "uncertainty": ["无实际评价"],
            }}))
        if request.kind == "review":
            focus = {
                "solo": "综合核对证据、竞争解释和实验对照，确认哪些判断还需复核",
                "domain": "核对最近工作和证据的适用范围",
                "method": "分离竞争性解释并明确可证伪的预测",
                "experiment": "预先固定对照、指标和独立复核方式",
            }[request.role]
            reviews = [{
                "target_id": target,
                "verdict": "eligible" if ids else "blocked",
                "strengths": ["模拟审查输入包含证据索引"] if ids else [],
                "weaknesses": ["离线替身不能核实论断" if ids else "缺少证据"],
                "supporting_evidence": ids[:1],
                "contradicting_evidence": [],
                "nearest_work": ids[:1],
                "uncertainty": ["模拟结果，仅检查流程"],
                "next_actions": [focus],
            } for target in request.data["targets"]]
            return Response(encode({"reviews": reviews}))
        raise ValueError(f"unsupported fixture: {request.kind}")
