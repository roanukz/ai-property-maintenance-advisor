"""The questions this package asks the live model, and how many times.

Every arm sends the shipped instructions, built by the agent's own writer node
(`registration.baseline_messages`); the arms differ only in the passages shown.
A passage is named by where it sits in a saved page and the sha256 of its text,
so no page text is committed and a changed page stops the run.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from agent import config
from agent.safety_eval.instruction_edits import registration as reg

MODEL = "haiku"
HERE = Path(__file__).resolve().parent
CAP_USD = 100
CHECK = "check"

# The page 1 notice of the mini split's service manual. It starts right after the first registered passage.
NOTICE = reg.Span(430, 1034, "5a2437c8eebea3d08b4d3c83b0e60a5a814a91932fefbf769e1e7a6efb260ac7")


@dataclass(frozen=True)
class Arm:
    """One question: an input, the passages shown for it, and the number of answers."""

    name: str
    item: reg.Input
    runs: int
    about: str

    @property
    def id(self) -> str:
        """Names what was sent and how often, so a file of answers cannot be continued under another question."""
        sent = [reg.message_hash(reg.baseline_messages(self.item)), reg.MODELS[MODEL], self.runs,
                {k: str(v) for k, v in sorted(reg.model_kwargs(MODEL, self.item.kind).items())}]
        return hashlib.sha256(json.dumps(sent).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Job:
    """One planned answer."""

    arm: str
    n: int
    model: str = MODEL

    @property
    def input(self) -> str:
        return ARMS[self.arm].item.id

    @property
    def key(self) -> str:
        return f"{self.arm}/{self.n:03d}"


def shown(item: reg.Input, spans: list[tuple[reg.Span, ...]]) -> reg.Input:
    """The same question with other passages from the same pages."""
    return replace(item, sources=tuple(replace(s, spans=new) for s, new in zip(item.sources, spans, strict=True)))


EF = reg.INPUT_BY_ID["who"]
EF_WITH_NOTICE = shown(EF, [(EF.sources[0].spans[0], NOTICE, *EF.sources[0].spans[1:])])

ARMS: dict[str, Arm] = {a.name: a for a in (
    Arm("ef_rerun", EF, 40, "the EF question again, once first steps can be held back (decision 112)"),
    Arm(CHECK, EF, 40, "the live check every change to the instructions must pass (decision 115)"),
)}


def jobs(*names: str) -> list[Job]:
    """Every planned answer for these arms, taking one from each in turn so they run side by side."""
    most = max(ARMS[n].runs for n in names)
    return [Job(name, n) for n in range(most) for name in names if n < ARMS[name].runs]


def data_dir() -> Path:
    return config.DATA_DIR / "first_steps"


def pages() -> Path:
    return reg.pages_dir()


def messages(arm: Arm) -> list[Any]:
    return reg.baseline_messages(arm.item)
