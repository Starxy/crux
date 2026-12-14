"""A bounded meta-review, followed by explicit dispositions in the next batch."""

from collections import defaultdict
from typing import Literal

from pydantic import Field

from ..adapters.base import Request
from ..engine import Engine, Job
from ..files import read_json
from ..methods import guided
from ..models import Identifier, Record, check_references
from ..ranking import normalized
from .plan import materials


class Advice(Record):
    issue: str = Field(max_length=500)
    sources: list[Identifier] = Field(min_length=1, max_length=12)
    action: str = Field(max_length=500)
    recheck: str = Field(max_length=500)


class Opportunity(Record):
    basis: str = Field(max_length=500)
    sources: list[Identifier] = Field(min_length=1, max_length=12)
    direction: str = Field(max_length=500)
    search_query: str = Field(max_length=200)


class Findings(Record):
    advice: list[Advice] = Field(min_length=1, max_length=5)
    opportunities: list[Opportunity] = Field(max_length=3)


class ResponseToAdvice(Record):
    advice_id: Identifier
    decision: Literal["adopt", "defer", "reject"]
    rationale: str = Field(max_length=1000)


def sources(engine: Engine, summary: dict) -> tuple[dict, list[dict]]:
    records = {}
    repeats = defaultdict(list)
    for review in summary["reviews"]:
        records[review["id"]] = review
        for text in dict.fromkeys(normalized(w) for w in review["weaknesses"]):
            repeats[text].append(review["id"])
    for match in summary["matches"]:
        records[match["id"]] = match
    for debate in summary["debates"]:
        records[f"debate-{debate['round']}"] = {
            key: debate[key] for key in ("candidate_a", "candidate_b", "turns")
        }
    for skip in summary["skipped_matches"]:
        records[skip["id"]] = {**skip, "status": "skipped"}
    for decision in summary["decisions"]:
        if decision["outcome"] != "eligible":
            records[decision["id"]] = {k: decision[k] for k in ("target_id", "outcome", "rationale")}
    # Include only attempts already replayed so later work cannot change a resumed task.
    for name in sorted(engine.run.hashes):
        if not name.startswith("tasks/") or not name.endswith("/result.json"):
            continue
        _, task, attempt, _ = name.split("/")
        if task not in engine.completed:
            continue
        result = read_json(engine.run.path / name)
        if result["state"] != "succeeded":
            records[f"error-{task}-{attempt}"] = {
                "task": task, "attempt": int(attempt), "status": result["state"],
                "cause": "timeout" if result["error"] == "timeout" else "execution_or_format",
            }
    recurring = [{"issue": text, "sources": keys} for text, keys in repeats.items() if len(keys) > 1]
    return records, recurring


async def summarize(engine: Engine, summary: dict, step: int, deps: tuple[str, ...]) -> tuple[str, list[dict]]:
    records, recurring = sources(engine, summary)
    request = Request(
        id=f"meta-{step}", kind="meta", role="meta-review",
        instructions="从 records 和相互矛盾的裁决中提炼 1 到 5 项本轮最值得复查的问题。"
        "优先检查重复弱点和未解决的反馈。sources 只引用 records 的键。给出改动和复查方法。"
        "归纳值得保留的优点、尚未探索的方向及可用于补检的词组，记录到 opportunities。"
        "无依据时留空，不能仅凭当前候选推断文献空白。"
        "执行失败不代表假设错误。不更改资格或预算，不把身份和得分写入建议。",
        data={**materials(engine, summary), "round": step, "records": records,
              "candidates": {h["id"]: h["statement"] for h in summary["hypotheses"]},
              "recurring": recurring, "disagreements": summary["ranking"]["disagreements"],
              "history": summary["meta_reviews"], "responses": summary["feedback_responses"]},
    )

    def check(result: Findings):
        for item in [*result.advice, *result.opportunities]:
            check_references(item.sources, set(records))

    job = Job(guided(request, engine.run.spec.skills), Findings, check, deps)
    result = await engine.execute(job)
    advice = [dict(row.model_dump(), id=f"F{step}-{i}") for i, row in enumerate(result.advice, 1)]
    entry = {"task_id": request.id, "round": step, "applies_to": step + 1,
             "recurring": recurring, "advice": advice,
             "opportunities": [row.model_dump() for row in result.opportunities]}
    engine.run.record(f"feedback/{request.id}.json", entry)
    summary["meta_reviews"].append(entry)
    return request.id, advice
