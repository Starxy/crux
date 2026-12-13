"""A replayable sequence of manuscript, simulated review, reply and meta-review."""

from typing import Annotated, Literal

from pydantic import Field

from ..bundles import manifest_bytes
from ..files import digest, encode
from ..models import Identifier, Record, check_references
from ..workflow.report import plain
from .claims import check_claim, claim
from .manuscript import manuscript
from .session import Session

Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Text = Annotated[str, Field(max_length=2000)]


class Author(Record):
    actor: Identifier
    actor_kind: Literal["agent", "human", "fixture"]


class Comment(Record):
    id: Identifier
    section: Literal["methods", "results", "limitations", "references"]
    request: Literal["clarify", "verify", "experiment"]
    concern: Text
    criterion: Text


class Review(Author):
    kind: Literal["review"]
    comments: list[Comment] = Field(min_length=1, max_length=30)


class Answer(Record):
    id: Identifier
    action: Literal["amend", "rebut", "defer", "supplement"]
    reason: Text
    addition: Text | None = None
    study_sha256: Hash | None = None
    evidence_ids: list[Identifier] = Field(default_factory=list)


class Replies(Author):
    kind: Literal["respond"]
    replies: list[Answer] = Field(min_length=1, max_length=30)


class Ruling(Record):
    id: Identifier
    disposition: Literal["addressed", "revise", "revalidate"]
    reason: Text


class Meta(Author):
    kind: Literal["meta"]
    rulings: list[Ruling] = Field(min_length=1, max_length=30)


class Event(Record):
    parent_sha256: Hash
    body: Annotated[Review | Replies | Meta, Field(discriminator="kind")]


class Paper(Record):
    version: Literal[1] = 1
    record: dict
    events: list[Event] = Field(default_factory=list, max_length=20)


def demo_review() -> Review:
    return Review(kind="review", actor="fixture-review", actor_kind="fixture", comments=[
        Comment(id="R1", section="methods", request="clarify",
                concern="等距样本的种子变化是否相当于重复独立抽样？",
                criterion="说明等距次序、观测单位和种子改变的范围。"),
        Comment(id="R2", section="limitations", request="experiment",
                concern="第二坐标的收益能否迁移到未用于选择方法的另一批记录？",
                criterion="需要另行批准的独立数据和相同评价条件下的复核。"),
    ])


def bind(items: list, active: dict):
    if sorted(item.id for item in items) != sorted(active):
        raise ValueError("address every active comment once, using its original ID")


def study_record(primary: Session, study: Session, prior: tuple[Session, ...]) -> dict:
    left, right = primary.case, study.case
    if (study.approval["kind"] != "attestation" or left.identity == right.identity
            or left.spec.inputs.question.statement != right.spec.inputs.question.statement
            or (left.spec.backend != "fake" and right.spec.backend == "fake")):
        raise ValueError("supplement needs a separate approved protocol for the same research question")
    seen = {(r.x, r.z, r.y) for source in (primary, *prior) for r in source.case.rows.values()}
    if any((right.rows[k].x, right.rows[k].z, right.rows[k].y) in seen for k in right.split.test):
        raise ValueError("supplement must have an unseen test set")
    return claim(study, [])


def response(item: Answer, comment: Comment, citations: set[str], studies: dict[str, Session],
             session: Session, prior: tuple[Session, ...]) -> dict | None:
    check_references(item.evidence_ids, citations)
    if comment.request == "experiment" and item.action not in {"defer", "supplement"}:
        raise ValueError("new experiment requested: provide a verified study or keep open")
    if (comment.request == "verify" and item.action not in {"defer", "supplement"}
            and not item.evidence_ids):
        raise ValueError("verification request requires checked evidence or an audited study")
    if (item.action == "supplement") != (item.study_sha256 is not None):
        raise ValueError("supply a study hash only when reporting a supplement")
    if item.action == "amend" and not item.addition:
        raise ValueError("amendment requires actual text")
    if item.addition and item.action not in {"amend", "supplement"}:
        raise ValueError("unexpected amendment")
    if item.study_sha256:
        study = studies.get(item.study_sha256)
        if not study or study.previous != item.study_sha256:
            raise ValueError("missing independently audited supplement")
        return study_record(session, study, prior)
    return None


def review_text(item: Review) -> bytes:
    lines = ["# 模拟审稿", "", f"来源 {item.actor}（{item.actor_kind}）。仅供本地复核。", ""]
    for row in item.comments:
        lines += [f"## {row.id} · {row.section} · {row.request}", "", plain(row.concern), "",
                  "处理标准　" + plain(row.criterion), ""]
    return "\n".join(lines).encode()


def render(session: Session, paper: Paper, studies: dict[str, Session]) -> tuple[dict, dict]:
    record = check_claim(session, paper.record)
    citations = {r["id"] for r in record["citations"]}
    active, replies, used, notes = {}, {}, set(), []
    cited: dict[str, Session] = {}
    revalidate: dict[str, tuple[Session, ...]] = {}
    version, status, next_action, author = 1, "draft", "review", None
    files = {"claim.json": encode(record)}
    files["v001.md"] = manuscript(session, record, version, notes)
    for index in range(len(paper.events) + 1):
        state = {"version": version, "status": status, "next": next_action, "pending": sorted(active),
                 "simulated": True, "events": index}
        files["snapshot.json"] = encode(Paper(record=record, events=paper.events[:index]).model_dump())
        files["status.json"] = encode(state)
        files["manuscript.md"] = files[f"v{version:03d}.md"]
        if index == len(paper.events):
            break
        event = paper.events[index]
        body = event.body
        if event.parent_sha256 != digest(manifest_bytes(files)):
            raise ValueError("manuscript version or prior review record does not match")
        if body.kind != next_action:
            raise ValueError(f"expected {next_action} at this point")
        filename = f"{index + 1:02d}-{body.kind}"
        files[filename + ".json"] = encode(body.model_dump())
        if isinstance(body, Review):
            for item in body.comments:
                if item.id.casefold() in used:
                    raise ValueError("repeated comment ID")
                used.add(item.id.casefold())
                active[item.id] = item
            files[filename + ".md"] = review_text(body)
            status, next_action = "under_review", "respond"
        elif isinstance(body, Replies):
            bind(body.replies, active)
            author = body.actor
            version += 1
            replies = {r.id: r for r in body.replies}
            lines = ["# 逐条回应", "", f"版本 v{version:03d} · {body.actor}（{body.actor_kind}）", ""]
            for key, item in replies.items():
                extra = response(item, active[key], citations, studies, session, revalidate.get(key, ()))
                lines += [f"## {key} · {item.action}", "", plain(active[key].concern), "",
                          "作者回应　" + plain(item.reason), ""]
                if item.evidence_ids:
                    lines += ["引用　" + "、".join(item.evidence_ids), ""]
                if item.addition:
                    if any(n["text"] == item.addition for n in notes):
                        raise ValueError("duplicate revision text")
                    notes.append({"id": key, "version": version, "text": item.addition})
                    lines += ["新增说明　" + plain(item.addition), ""]
                if extra:
                    cited[item.study_sha256] = studies[item.study_sha256]
                    target = f"study-{item.study_sha256}.json"
                    files[target] = encode(extra)
                    lines += [f'[另行核验的补实验]({target}) · {extra["conclusion"]["outcome"]}', ""]
                    notes.append({"id": key, "version": version,
                                  "text": f'补实验 {item.study_sha256} · {extra["conclusion"]["outcome"]}'})
                if item.action == "defer":
                    lines += ["待解决。当前回应没有完成此项要求。", ""]
            files[filename + ".md"] = "\n".join(lines).encode()
            files[f"v{version:03d}.md"] = manuscript(session, record, version, notes)
            status, next_action = "awaiting_meta_review", "meta"
        else:
            bind(body.rulings, active)
            if author.casefold() == body.actor.casefold():
                raise ValueError("a different reviewer must assess the responses")
            lines = ["# 模拟元审查", "", f"复核人 {body.actor}（{body.actor_kind}）", ""]
            back = False
            for item in body.rulings:
                if item.disposition == "addressed":
                    if replies[item.id].action == "defer":
                        raise ValueError("deferred comments cannot be closed")
                    del active[item.id]
                if item.disposition == "revalidate":
                    back = True
                    # Another validation requires test observations unseen at this ruling.
                    revalidate[item.id] = tuple(cited.values())
                    active[item.id] = active[item.id].model_copy(update={"request": "experiment"})
                lines += [f"- {item.id} · {item.disposition} · {plain(item.reason)}"]
            status = "revalidate" if back else "revision_requested" if active else "review_complete"
            next_action = "respond" if active else "review"
            lines += ["", "当前未解决事项　" + ("、".join(active) or "无"), "",
                      "本次模拟审查不代表真实同行评审或录用。", ""]
            files[filename + ".md"] = "\n".join(lines).encode()
    return files, state
