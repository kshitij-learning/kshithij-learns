"""Pipelines as validated data (baseline §6.1, D4; B07).

Loading refuses a pipeline with an unknown prerequisite, a cycle, an unknown queue or scope.
`stages()` orders the steps: a subject-wide step is a barrier, so it is a stage of its own;
the node steps between barriers form one stage, run topic group by topic group.
"""

import tomllib
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Literal

from pydantic import Field

from kshitij.kernel.models import StrictModel

PIPELINES_FILE = Path(__file__).with_name("pipelines.toml")
QUEUES = ("transcription", "mapping", "layers", "matching", "default")
Scope = Literal["node", "subject"]


class StepSpec(StrictModel):
    scope: Scope
    after: list[str] = Field(default_factory=list)
    queue: Literal["transcription", "mapping", "layers", "matching", "default"]
    prompt_version: str = ""


class PipelineSpec(StrictModel):
    steps: dict[str, StepSpec] = Field(min_length=1)


class PipelinesFile(StrictModel):
    pipelines: dict[str, PipelineSpec]


@dataclass(frozen=True)
class Stage:
    index: int
    scope: Scope
    steps: tuple[str, ...]  # in dependency order


@dataclass(frozen=True)
class Pipeline:
    name: str
    steps: dict[str, StepSpec]
    stages: tuple[Stage, ...]

    def stage_of(self, step: str) -> Stage:
        return next(stage for stage in self.stages if step in stage.steps)


def _stages(name: str, steps: dict[str, StepSpec]) -> tuple[Stage, ...]:
    for step, spec in steps.items():
        unknown = [p for p in spec.after if p not in steps]
        if unknown:
            raise ValueError(f"pipeline {name}: {step} waits for unknown {', '.join(unknown)}")
    try:
        order = list(TopologicalSorter({s: spec.after for s, spec in steps.items()}).static_order())
    except CycleError as exc:
        raise ValueError(f"pipeline {name} has a cycle: {' → '.join(exc.args[1])}") from exc

    # A step's level counts the subject-wide barriers before it. Node steps of one level form
    # one stage; each subject step of that level follows as a stage of its own.
    level: dict[str, int] = {}
    for step in order:
        level[step] = max(
            (level[p] + (steps[p].scope == "subject") for p in steps[step].after), default=0
        )
    keyed: dict[tuple[int, int], list[str]] = {}
    for step in order:
        keyed.setdefault((level[step], steps[step].scope == "subject"), []).append(step)
    stages: list[Stage] = []
    for (_, is_subject), members in sorted(keyed.items()):
        if is_subject:
            for member in members:  # one stage each, in order
                stages.append(Stage(len(stages), "subject", (member,)))
        else:
            stages.append(Stage(len(stages), "node", tuple(members)))
    return tuple(stages)


def load_pipelines(path: Path = PIPELINES_FILE) -> dict[str, Pipeline]:
    parsed = PipelinesFile.model_validate(tomllib.loads(path.read_text()))
    return {
        name: Pipeline(name, spec.steps, _stages(name, spec.steps))
        for name, spec in parsed.pipelines.items()
    }
