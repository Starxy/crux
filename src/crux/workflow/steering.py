"""A scientist can fork a verified search without editing its history or scores."""

from pathlib import Path

from pydantic import Field

from ..files import digest, read_json
from ..models import Identifier, PriorOverview, Proposal, Record, ReviewedIdea, ScientistInput, Steering
from ..storage import RunSpec, now, search_source


class Comment(Record):
    target_id: Identifier
    comment: str


class Feedback(ScientistInput):
    refined_goal: str | None = None
    reviews: list[Comment] = Field(default_factory=list, max_length=8)


def steer(path: Path, feedback: Path, backend: str) -> tuple[Path, RunSpec]:
    path = path.resolve()
    workspace, original, result = search_source(path, backend, allow_paused=True)
    update = Feedback.model_validate(read_json(feedback))
    previous = original.scientist or ScientistInput()
    novelty = (update.require_novelty if "require_novelty" in update.model_fields_set
               else previous.require_novelty)
    if not any(update.model_dump(exclude={"require_novelty"}).values()) and novelty == previous.require_novelty:
        raise ValueError("provide a revised goal, constraint, criterion, idea, feedback or review")
    pool = {h["id"]: h for h in result["hypotheses"]}
    reviewed = []
    for item in update.reviews:
        if item.target_id not in pool or any(r.target_id == item.target_id for r in reviewed):
            raise ValueError("unknown or repeated prior hypothesis")
        proposal = Proposal.model_validate({k: pool[item.target_id][k] for k in Proposal.model_fields})
        reviewed.append(ReviewedIdea(**item.model_dump(), proposal=proposal))
    overview = result.get("overview")
    prior = PriorOverview(**{k: overview[k] for k in PriorOverview.model_fields}) if overview else None
    steering = Steering(run_id=path.name, manifest_sha256=digest((path / "manifest.json").read_bytes()),
                        prior_goal=original.inputs.question.statement, prior_overview=prior, reviews=reviewed)
    scientist = ScientistInput(
        constraints=previous.constraints + update.constraints, criteria=previous.criteria + update.criteria,
        feedback=previous.feedback + update.feedback, hypotheses=update.hypotheses, require_novelty=novelty,
    )
    inputs = original.inputs.model_dump()
    if update.refined_goal:
        inputs["question"]["statement"] = update.refined_goal
    spec = RunSpec.model_validate({
        **original.model_dump(), "inputs": inputs, "scientist": scientist, "steering": steering,
        "created_at": now(),
    })
    return workspace, spec
