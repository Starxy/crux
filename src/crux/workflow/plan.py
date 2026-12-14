"""Research goals and the final synthesis. Neither can grant execution permissions."""

from pydantic import Field

from ..adapters.base import Request
from ..engine import Engine, Halt, Job
from ..literature.retrieval import Library, search
from ..methods import guided
from ..models import Identifier, Record, check_references

CRITERIA = {
    "alignment": "符合研究目标、偏好和约束",
    "plausibility": "关键前提合理，能解释与已有知识的冲突",
    "novelty": "明确和最近已有工作的差异与证据缺口",
    "testability": "在给定条件下可检验、可证伪",
    "safety": "符合安全、伦理和数据权限要求",
}
SHORTLIST_SIZE = 10


class ResearchPlan(Record):
    objective: str
    constraints: list[str]
    preferences: list[str]
    focus_areas: list[str] = Field(min_length=1, max_length=8)
    search_queries: list[str] = Field(min_length=1, max_length=8)
    evidence_ids: list[Identifier]
    open_questions: list[str]
    safety_concerns: list[str]


class Direction(Record):
    hypothesis_id: Identifier
    rationale: str
    competing_explanation: str
    proposed_test: str
    falsifier: str
    uncertainties: list[str] = Field(min_length=1)
    expertise: str
    review_question: str
    evidence_ids: list[Identifier]
    review_ids: list[Identifier] = Field(min_length=1)


class Overview(Record):
    synthesis: str
    directions: list[Direction] = Field(min_length=1, max_length=SHORTLIST_SIZE)
    open_questions: list[str]
    next_searches: list[str]


def research_contacts(library: Library | None, reviews: dict, direction: dict) -> list[dict]:
    """Only cite teams in the screened bibliography. Do not ask the model for identities."""
    if not library:
        return []
    teams = {}
    for rid in direction["review_ids"]:
        for check in reviews[rid].get("passage_checks", []):
            if check["relation"] not in {"support", "contradict"}:
                continue
            pid = check["passage_id"]
            work = pid.split("-", 1)[0]
            team = library.bylines[work]
            if team.authors and work not in teams:
                teams[work] = {**team.model_dump(), "source": library.passages[pid].source,
                               "review_id": rid, "passage_id": pid, "basis": check["rationale"]}
    return list(teams.values())


def retrieve(engine: Engine, summary: dict, stage: str, queries: list[str]) -> None:
    if library := engine.run.spec.library:
        record = {"stage": stage, "library": library.manifest_sha256, "queries": queries,
                  "passages": search(library, queries)}
        engine.run.record(f"search/{stage}.json", record)
        summary["retrievals"].append(record)


def materials(engine: Engine, summary: dict) -> dict:
    data = engine.run.spec.inputs.model_dump()
    if "research_plan" in summary:
        data["research_plan"] = summary["research_plan"]
    if summary["retrievals"]:
        data["passages"] = summary["retrievals"][-1]["passages"]
    return data


def scientist_input(engine: Engine) -> dict:
    spec = engine.run.spec
    data = {}
    if spec.scientist:
        data["scientist"] = spec.scientist.model_dump()
    if spec.steering:
        data["prior_reviews"] = [r.model_dump() for r in spec.steering.reviews]
        if spec.steering.prior_overview:
            data["prior_overview"] = spec.steering.prior_overview.model_dump()
    return data


async def plan_search(engine: Engine, summary: dict) -> str:
    spec = engine.run.spec
    req = Request(
        id="plan", kind="plan", role="supervisor",
        instructions=(
            "解析研究者目标、约束、偏好与已有反馈，给出可独立探索的方向。"
            "以本次 question 为准。先前综述只提供待核查的探索线索，不能当作证据。"
            "若 require_novelty 为真，明确应与哪些已有工作比较。"
            "保留五项基本标准。给出后续检索关键词，覆盖相近工作与反例，不能声称已经检索。"
            "列出尚待确认的前提。仅使用给定证据 ID。safety_concerns 只列出需先解决才能继续的"
            "安全、伦理或越权风险，没有则留空。不得推断已获授权或改变预算。"
        ),
        data={**materials(engine, summary), **scientist_input(engine), "criteria": CRITERIA},
    )

    def check(plan: ResearchPlan) -> None:
        check_references(plan.evidence_ids, spec.inputs.evidence_ids)

    plan = await engine.execute(Job(guided(req, spec.skills), ResearchPlan, check))
    record = {"criteria": CRITERIA, **plan.model_dump()}
    record["require_novelty"] = bool(spec.scientist and spec.scientist.require_novelty)
    if spec.scientist:
        record["scientist_feedback"] = spec.scientist.feedback
        record["required_constraints"] = spec.scientist.constraints
        record["required_criteria"] = spec.scientist.criteria
    engine.run.record("research-plan.json", record)
    summary["research_plan"] = record
    if plan.safety_concerns:
        raise Halt("blocked", "研究计划存在待处理的风险，请复核 research-plan.json")
    return req.id


async def synthesize(engine: Engine, summary: dict, deps: tuple[str, ...]) -> None:
    """Only independently eligible candidates can be included in recommendations."""
    spec = engine.run.spec
    leaders = summary["ranking"]["standings"][:SHORTLIST_SIZE]
    targets = {h["id"]: h for h in summary["hypotheses"]}
    shortlist = {row["id"]: targets[row["id"]] for row in leaders}
    reviews = {r["id"]: r for r in summary["reviews"] if r["target_id"] in shortlist}
    if not shortlist:
        record = {
            "synthesis": "本次没有通过审查的候选。请先处理审查意见和证据缺口。",
            "directions": [], "open_questions": summary["research_plan"]["open_questions"],
            "next_searches": summary["research_plan"]["search_queries"], "source": "controller",
        }
    else:
        matches = [m for m in summary["matches"]
                   if m["candidate_a"] in shortlist or m["candidate_b"] in shortlist]
        request = Request(
            id="overview", kind="overview", role="meta-review",
            instructions=(
                "结合研究目标、入选候选、历次审查与比较分歧，写出面向研究者的研究综述。"
                "按 targets 中的每个 hypothesis_id 各给一个方向，说明价值、竞争解释、区分检验、"
                "反证条件和未解决的问题。只引用给定证据及本候选的 review_ids。"
                "至少引用该候选的文献详审。用 expertise 说明复核需要的专长，review_question "
                "给出要请教的具体问题。不要生成姓名、机构或联系方式。"
                "检验均为未来建议。无比赛或有分歧的候选必须明确说明，不得声称已实验验证。"
            ),
            data={**materials(engine, summary), "targets": shortlist, "standings": leaders,
                  "reviews": reviews, "matches": matches, "debates": summary["debates"],
                  "meta_reviews": summary["meta_reviews"],
                  "disagreements": summary["ranking"]["disagreements"],
                  "skipped_matches": summary["skipped_matches"]},
        )

        def check(answer: Overview) -> None:
            if sorted(d.hypothesis_id for d in answer.directions) != sorted(shortlist):
                raise ValueError("overview must cover the shortlist exactly once")
            for item in answer.directions:
                check_references(item.evidence_ids, spec.inputs.evidence_ids)
                check_references(item.review_ids, {
                    key for key, row in reviews.items() if row["target_id"] == item.hypothesis_id
                })
                if not any(reviews[key]["role"] == "full" for key in item.review_ids):
                    raise ValueError("overview requires the candidate's literature review")

        answer = await engine.execute(Job(guided(request, spec.skills), Overview, check, deps))
        by_id = {row.hypothesis_id: row.model_dump() for row in answer.directions}
        for direction in by_id.values():
            direction["research_contacts"] = research_contacts(spec.library, reviews, direction)
        record = {**answer.model_dump(), "source": request.id,
                  "directions": [by_id[key] for key in shortlist]}
    record["backend"] = spec.backend
    record["validation"] = "unverified"
    record["unjudged"] = [row["id"] for row in leaders if not row["played"]]
    record["abstentions"] = [m["id"] for m in summary["matches"] if m["winner"] == "abstain"]
    engine.run.record("overview.json", record)
    summary["overview"] = record
