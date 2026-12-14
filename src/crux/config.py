"""Bounds for a single Co-Scientist search. No execution privileges in input files."""

from typing import Literal

from pydantic import Field

from .models import Record


class Generation(Record):
    workers: int = Field(default=2, ge=1, le=8)
    ideas_per_worker: int = Field(default=2, ge=1, le=8)
    strategies: list[Literal["literature", "debate", "assumptions", "expansion"]] = Field(
        default_factory=lambda: ["literature", "debate", "assumptions", "expansion"],
        min_length=1, max_length=8,
    )
    expand: bool = True

    @property
    def initial_count(self) -> int:
        return self.workers * self.ideas_per_worker


class Evolution(Record):
    max_rounds: int = Field(default=1, ge=0, le=5)
    survivors: int = Field(default=1, ge=1, le=8)
    children_per_survivor: int = Field(default=1, ge=1, le=4)
    strategies: list[Literal["grounding", "feasibility", "inspiration", "combine",
                             "simplify", "alternative"]] = Field(
        default_factory=lambda: ["grounding", "simplify", "combine", "inspiration", "feasibility", "alternative"],
        min_length=1, max_length=8,
    )


class Ranking(Record):
    initial_elo: int = Field(default=1200, ge=0, le=5000)
    k_factor: int = Field(default=24, ge=1, le=100)
    max_matches: int = Field(default=4, ge=0, le=200)
    seed: int = 42
    debate_rounds: int = Field(default=1, ge=0, le=3)


class Limits(Record):
    max_concurrent_agents: int = Field(default=2, ge=1, le=8)
    max_agent_invocations: int = Field(default=20, ge=1, le=500)
    per_task_timeout_seconds: int = Field(default=120, ge=1, le=3600)
    max_wall_clock_seconds: int = Field(default=900, ge=1, le=86400)
    max_retries: int = Field(default=1, ge=0, le=3)


class Config(Record):
    generation: Generation = Field(default_factory=Generation)
    evolution: Evolution = Field(default_factory=Evolution)
    ranking: Ranking = Field(default_factory=Ranking)
    limits: Limits = Field(default_factory=Limits)
