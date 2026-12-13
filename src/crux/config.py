"""Small deterministic defaults. Loading a file cannot grant execution rights."""

from typing import Literal, Self

from pydantic import Field

from .models import Record

AgentMode = Literal["single", "multi"]
MODE_NAMES = {"single": "单智能体", "multi": "多智能体"}


class Generation(Record):
    workers: int = Field(default=2, ge=1, le=8)
    ideas_per_worker: int = Field(default=2, ge=1, le=8)

    @property
    def initial_count(self) -> int:
        return self.workers * self.ideas_per_worker


class Evolution(Record):
    max_rounds: int = Field(default=1, ge=0, le=5)
    survivors: int = Field(default=1, ge=1, le=8)
    children_per_survivor: int = Field(default=1, ge=1, le=4)
    feedback: bool = False
    strategies: list[Literal["revision", "simplify", "combine", "alternative"]] = Field(
        default_factory=lambda: ["revision"], min_length=1, max_length=8,
    )


class Ranking(Record):
    initial_elo: int = Field(default=1200, ge=0, le=5000)
    k_factor: int = Field(default=24, ge=1, le=100)
    max_matches: int = Field(default=4, ge=0, le=200)
    shuffle_positions: bool = True
    allow_abstain: bool = True
    seed: int = 42
    proximity: Literal["lexical", "mechanism"] = "lexical"
    adaptive: bool = False
    debate_rounds: int = Field(default=0, ge=0, le=3)


class Limits(Record):
    max_concurrent_agents: int = Field(default=2, ge=1, le=8)
    max_agent_invocations: int = Field(default=20, ge=1, le=500)
    per_task_timeout_seconds: int = Field(default=120, ge=1, le=3600)
    max_wall_clock_seconds: int = Field(default=900, ge=1, le=86400)
    max_retries: int = Field(default=1, ge=0, le=3)


class Execution(Record):
    default_backend: str = Field(default="fake", pattern="^fake$")
    allow_gpu: bool = False
    allow_remote_execution: bool = False
    allow_unapproved_external_writes: bool = False

    def model_post_init(self, __context: object) -> None:
        if self.allow_gpu or self.allow_remote_execution or self.allow_unapproved_external_writes:
            raise ValueError("unsupported execution permission")


class Config(Record):
    profile: str = "local-smoke"
    agent_mode: AgentMode = "multi"
    generation: Generation = Field(default_factory=Generation)
    evolution: Evolution = Field(default_factory=Evolution)
    ranking: Ranking = Field(default_factory=Ranking)
    limits: Limits = Field(default_factory=Limits)
    execution: Execution = Field(default_factory=Execution)

    def with_mode(self, mode: AgentMode) -> Self:
        """Apply an invocation override without mutating a shared configuration."""
        return self.model_validate({**self.model_dump(), "agent_mode": mode})
