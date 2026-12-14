"""Strict records shared by the CLI, workflow and adapters."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator


def portable_name(name: str) -> str:
    # IDs also become file names on Windows.
    if name.upper() in {"CON", "PRN", "AUX", "NUL"} or (
        len(name) == 4 and name[:3].upper() in {"COM", "LPT"} and name[3] in "123456789"
    ):
        raise ValueError("reserved file name")
    return name


Identifier = Annotated[
    str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"), AfterValidator(portable_name)
]
Nonempty = Annotated[list[str], Field(min_length=1)]
Verdict = Literal["eligible", "revise", "reject", "blocked"]
Winner = Literal["a", "b", "tie", "abstain"]


class Record(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, str_min_length=1,
        allow_inf_nan=False, hide_input_in_errors=True,
    )


class ResearchQuestion(Record):
    id: Identifier = "Q001"
    project_id: Identifier
    statement: str
    scope: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)


class Evidence(Record):
    id: Identifier
    source_id: str
    locator: str
    claim: str
    polarity: Literal["support", "contradict", "context", "unknown"]
    accessed_at: str
    verification_status: Literal["metadata_verified", "fulltext_checked", "claim_verified", "unknown"]

    @field_validator("accessed_at")
    @classmethod
    def check_date(cls, value: str) -> str:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("use YYYY-MM-DD")
        return value


class Inputs(Record):
    question: ResearchQuestion
    evidence: list[Evidence] = Field(default_factory=list)

    @model_validator(mode="after")
    def distinct_evidence(self) -> Self:
        if len({item.id.lower() for item in self.evidence}) != len(self.evidence):
            raise ValueError("duplicate evidence ID")
        return self

    @property
    def evidence_ids(self) -> set[str]:
        return {item.id for item in self.evidence}


class Cited(Record):
    supporting_evidence: list[Identifier]
    contradicting_evidence: list[Identifier]

    def check_evidence(self, known: set[str]) -> None:
        check_references(self.supporting_evidence + self.contradicting_evidence, known)


def check_references(ids: list[str], known: set[str]) -> None:
    if set(ids) - known:
        raise ValueError(f"unknown evidence IDs: {sorted(set(ids) - known)}")
    if len(set(ids)) != len(ids):
        raise ValueError("repeated or conflicting evidence ID")


class Idea(Cited):
    statement: str
    mechanism: str
    assumptions: Nonempty
    testable_predictions: Nonempty
    falsification_conditions: Nonempty


class Proposal(Idea):
    """Model output has no authority over identity, ancestry or status."""

    competing_explanations: Nonempty


class ScientistInput(Record):
    """Untrusted research content only. Operational parameters belong to Config."""

    constraints: list[str] = Field(default_factory=list, max_length=16)
    criteria: list[str] = Field(default_factory=list, max_length=16)
    feedback: list[str] = Field(default_factory=list, max_length=16)
    hypotheses: list[Proposal] = Field(default_factory=list, max_length=8)
    require_novelty: bool = False


class ReviewedIdea(Record):
    target_id: Identifier
    comment: str
    proposal: Proposal


class PriorOverview(Record):
    """Carry research questions forward without old rankings, votes or eligibility."""

    synthesis: str
    open_questions: list[str]
    next_searches: list[str]


class Steering(Record):
    run_id: Identifier
    manifest_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    prior_goal: str
    prior_overview: PriorOverview | None
    reviews: list[ReviewedIdea] = Field(max_length=8)


class Hypothesis(Proposal):
    id: Identifier
    question_id: Identifier
    parent_ids: list[Identifier]


class Review(Cited):
    target_id: Identifier
    verdict: Verdict
    strengths: list[str]
    weaknesses: list[str]
    nearest_work: list[str]
    uncertainty: list[str]
    next_actions: Nonempty

    @model_validator(mode="after")
    def explain(self) -> Self:
        if self.verdict == "eligible" and not self.strengths:
            raise ValueError("eligible verdict needs a strength")
        if self.verdict != "eligible" and not self.weaknesses:
            raise ValueError("adverse verdict needs a weakness")
        return self


class Pairwise(Record):
    candidate_a: Identifier
    candidate_b: Identifier
    winner: Winner
    rationale: str
    evidence_ids: list[Identifier]
    uncertainty: list[str]


class Decision(Record):
    id: Identifier
    target_id: Identifier
    inputs: list[Identifier]
    outcome: str
    rationale: str
    actor: str
    timestamp: str


class Task(Record):
    id: Identifier
    type: str
    inputs: list[Identifier]
    dependencies: list[Identifier]
    output_schema: str
    deadline_seconds: int = Field(gt=0)
    idempotency_key: str
    attempts: int = Field(ge=0)
    state: Literal[
        "pending", "running", "succeeded", "retryable_failed", "failed", "cancelled", "blocked"
    ]
