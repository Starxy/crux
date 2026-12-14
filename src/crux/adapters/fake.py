"""Deterministic fixtures. These outputs have no scientific evidentiary value."""

from pathlib import Path

from ..files import digest, encode
from .base import Request, Response


class FakeAdapter:
    name = "fake"
    version = "fixture-2"

    async def invoke(self, request: Request, *, workdir: Path) -> Response:
        ids = [item["id"] for item in request.data["evidence"]]
        if request.kind == "plan":
            question = request.data["question"]
            return Response(encode({
                "objective": question["statement"].splitlines()[0].lstrip("# ").strip() or "模拟计划",
                "constraints": question["scope"],
                "preferences": question["acceptance_criteria"],
                "focus_areas": ["比较机制", "排除测量误差"],
                "search_queries": ["对照", "替代解释", "pairwise", "debate"],
                "evidence_ids": ids, "open_questions": ["哪些观测可以排除竞争解释？"],
                "safety_concerns": [],
            }))
        if request.kind == "overview":
            return Response(encode({
                "synthesis": "离线流程演示。下列方向未经实验验证，不能据此作科研判断。",
                "directions": [{
                    "hypothesis_id": key, "rationale": "模拟排序，需复核证据和对照",
                    "competing_explanation": h["competing_explanations"][0],
                    "proposed_test": "在同等条件下比较两种解释的预测",
                    "expertise": "研究设计与评价", "review_question": "该对照能排除替代解释吗？",
                    "falsifier": h["falsification_conditions"][0], "uncertainties": ["模拟输出"],
                    "evidence_ids": ids[:1], "review_ids": [
                        rid for rid, r in request.data["reviews"].items() if r["target_id"] == key
                    ],
                } for key, h in request.data["targets"].items()],
                "open_questions": ["如何确认观测的独立性？"], "next_searches": ["反例"],
            }))
        if request.kind in {"generate", "baseline", "evolve"}:
            proposals = []
            for index in range(request.data["count"]):
                label = digest(f"{request.id}/{index + 1}".encode())[:10]
                proposals.append({
                    "statement": f"模拟候选 {label}，待检验",
                    "mechanism": f"模拟机制 {label}",
                    "assumptions": ["样例中的比较条件可固定"],
                    "competing_explanations": ["变化也可能来自测量噪声"],
                    "supporting_evidence": ids[:1], "contradicting_evidence": [],
                    "testable_predictions": ["在相同条件下重复观察方向一致"],
                    "falsification_conditions": ["在固定对照下差异消失"],
                })
            result = {"proposals": proposals}
            if request.kind == "baseline":
                result.update(review_notes="仅模拟单智能体自查，暂无科学结论",
                              search_queries=["pairwise", "debate"])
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
            }], "opportunities": [{
                "basis": "模拟复查提出了可检验预测", "sources": list(request.data["records"])[:1],
                "direction": "探索其他可能的偏差来源", "search_query": "positional bias",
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
                "initial": "进入文献审查与前提核验",
                "full": "复核最近工作和已知观测",
                "deep": "核查关键前提与失败条件",
            }[request.role]
            passages = request.data.get("passages", {})
            passes = bool(ids or passages) or request.role == "initial"
            reviews = [{
                "target_id": target,
                "verdict": "eligible" if passes else "blocked",
                "strengths": (["可进行模拟详审"] if request.role == "initial" else
                              ["模拟审查输入包含证据索引"] if passes else []),
                "weaknesses": ["离线替身不能核实论断" if passes else "缺少证据"],
                "supporting_evidence": ids[:1],
                "contradicting_evidence": [],
                "nearest_work": ids[:1],
                "uncertainty": ["模拟结果，仅检查流程"],
                "next_actions": [focus],
            } for target in request.data["targets"]]
            for row in reviews:
                if request.role == "initial":
                    row["weaknesses"] = ["初筛不作证据判断"]
                if request.role == "full":
                    row.update(novelty="uncertain", novelty_basis="没有独立检索结果", observations=[],
                               passage_checks=[], rechecks=[
                                   {"advice_id": r["id"], "finding": "uncertain", "rationale": "仅模拟复查"}
                                   for r in request.data.get("recheck", [])
                               ])
                    for key, passage in passages.items():
                        if len(passage["text"]) >= 12:
                            row["passage_checks"].append({
                                "passage_id": key, "excerpt": passage["text"][:60],
                                "relation": "context", "rationale": "仅用于测试原文定位，未核实支持关系",
                            })
                            break
                if request.role == "deep":
                    item = request.data["targets"][row["target_id"]]
                    row.update(premise_checks=[{
                        "index": i, "essential": True,
                        "parts": [{"claim": claim, "assessment": "uncertain",
                                   "rationale": "仅演示拆解", "evidence_ids": []}],
                    } for i, claim in enumerate(item["assumptions"], 1)],
                        simulation=["模拟比较两种解释的预测"], failure_scenario="观测无法区分机制")
            return Response(encode({"reviews": reviews}))
        raise ValueError(f"unsupported fixture: {request.kind}")
