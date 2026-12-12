"""Deterministic fixtures. These outputs have no scientific evidentiary value."""

from pathlib import Path

from ..files import encode
from .base import Request, Response


class FakeAdapter:
    name = "fake"
    version = "fixture-1"

    async def invoke(self, request: Request, *, workdir: Path) -> Response:
        ids = [item["id"] for item in request.data["evidence"]]
        if request.kind == "review":
            focus = {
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
