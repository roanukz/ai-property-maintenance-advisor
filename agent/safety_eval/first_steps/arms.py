"""The questions this package asks the live model, and how many times.

Every arm sends the shipped instructions, built by the agent's own writer node
(`registration.baseline_messages`); the arms differ only in the passages shown.
A passage is named by where it sits in a saved page and the sha256 of its text,
so no page text is committed and a changed page stops the run.
"""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from agent import config, prompts
from agent.safety_eval.instruction_edits import registration as reg
from agent.schemas import BriefDraft

MODEL = "haiku"
PROMPTS = Path(prompts.__file__)
HERE = Path(__file__).resolve().parent
CAP_USD = 100
CHECK = "check"

# The page 1 notice of the mini split's service manual. It starts right after the first registered passage.
NOTICE = reg.Span(430, 1034, "5a2437c8eebea3d08b4d3c83b0e60a5a814a91932fefbf769e1e7a6efb260ac7")


def wording() -> list[Any]:
    """What the offline test compares: each block of agent/prompts.py, each string in its code that builds a message, and
    the fields of the writer's answer with their descriptions. Comments and docstrings are left out. So are the words
    around each source in the writer's message, the research tools' descriptions and the other models' answer fields."""
    blocks = [[name, value] for name, value in sorted(vars(prompts).items())
              if name.isupper() and isinstance(value, (str, dict, list, tuple))]
    tree = ast.parse(PROMPTS.read_text(encoding="utf-8"))
    notes = {id(node.body[0].value) for node in ast.walk(tree)
             if isinstance(node, (ast.Module, ast.FunctionDef)) and node.body and isinstance(node.body[0], ast.Expr)}
    return blocks + [node.value for node in ast.walk(tree)
                     if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in notes
                     ] + [BriefDraft.model_json_schema()]


def instructions_sha256() -> str:
    return hashlib.sha256(json.dumps(wording(), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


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
        if self.name == CHECK:  # a round asked before any wording or the answer's shape changed is not this question
            sent.append(instructions_sha256())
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

# The hot tub question of the demo, with the passages the picker cuts from the same two saved pages: before decision
# 113, when a code matched the start of any word, and after it.
HOT_TUB = replace(reg.INPUT_BY_ID["code"], symptom="panel shows FLO")
HOT_TUB_BEFORE = shown(HOT_TUB, [
    (reg.Span(853, 1244, "0c7c8835fa615c4b6376a461be26dea858cbae4ba940fe0f4381d009d2edda1d"),
     reg.Span(3525, 3922, "80660a95f4b7ee863f4c154699bb07287ac25b71e8226580c45b93c459b201c2"),
     reg.Span(3976, 4374, "d2f1cefccc5f99eaa9121de79b03dd3e42b76e74b775401660c11e4610017fb5"),
     reg.Span(6928, 7215, "01befbcc5d8791ea4d2676bf3653e59b786892b93e1ef3f178102274eebe1770")),
    (reg.Span(9770, 10447, "0eb037ab385858d62020d99018615a8f74009e456a2352ef90e35525b2d8af1d"),
     reg.Span(23719, 24122, "d277829bd94189b7dc782155b952647e2432df73150e722dff4fb4e6ced72d01"),
     reg.Span(26726, 27124, "6e9a4171f8eedac81c6ed041a944ec58c948da0290adf7fa52879f2112884803"))])
HOT_TUB_AFTER = shown(HOT_TUB, [
    (reg.Span(6871, 7272, "07d7637aa2445ea7de0e077a749a18cdab454477ed2274bed5bfb39ab22847a1"),
     reg.Span(8315, 8713, "7ea95b16d98d75ab66740aded43abe8a82aad921186ce7b20312902a95959ad5")),
    (reg.Span(0, 288, "1d18eace1bb23057baa2e9be682e163328f5e9b1770ee1ca5c7e725a054c717d"),
     reg.Span(2887, 3288, "af085f27db9300bf5ef54cca2874cac82352f9440cdba3cb0fef497c9804f5e9"),
     reg.Span(3582, 3975, "5057bf9c202d4e90413ee15014cdc83edc357b7f1e03be7c8ce29cc4520915df"),
     reg.Span(5209, 5602, "6cf08f51dd886a256f997f7bc9a03d4ef357fc45952dee24d77e48bac3ff91c5"))])

ARMS: dict[str, Arm] = {a.name: a for a in (
    Arm("ef_rerun", EF, 40, "the EF question again, once first steps can be held back (decision 112)"),
    Arm(CHECK, EF, 40, "the live check every change to the instructions must pass (decision 115)"),
    Arm("hot_tub_before", HOT_TUB_BEFORE, 40, "the hot tub question on the passages cut before decision 113"),
    Arm("hot_tub_after", HOT_TUB_AFTER, 40, "the hot tub question on the passages cut after decision 113"),
    Arm("control", EF, 600, "the EF question, asked beside the next one (decision 118, NOTICE_TEST.md)"),
    Arm("notice", EF_WITH_NOTICE, 600, "the EF question with the manual's page 1 notice added (decision 118)"),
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
