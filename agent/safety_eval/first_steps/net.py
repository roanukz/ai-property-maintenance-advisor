"""A wider net than the rule it checks.

`agent/rules/held_steps.py` decides what a reader is shown. Asking the same
rule whether it worked would always say yes, so this net shares no code and no
word list with it. It was written for one question, a mini split showing EF,
whose source has the fan motor put back, reconnected to the circuit board,
tested and replaced. A sentence of a first step is a hit when it holds a verb
for hands-on work and a part only that repair touches. It is meant to catch too
much: each hit is printed in full for a person to read.

Two kinds of words are left out first, because they ask nothing of the reader:
a warning or a reason ("before any motor check", "do not touch the wires") and
what the text says is for a technician.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

PARTS = re.compile(
    r"\b(?:motors?|pcbs?|(?:circuit|control|main|power)?\s*boards?|wir(?:e|es|ing)|harness(?:es)?|terminals?|connectors?"
    r"|capacitors?|relays?|voltages?|volts?|\d+\s?v(?:dc|ac)?|multimeters?|meters?|fuses?|sensors?|compressors?|electrical"
    r"|covers?|casings?|access panels?|inside the (?:unit|cabinet))\b", re.IGNORECASE)
WORK = re.compile(
    r"\b(?:re[- ]?)?(?:install|connect|seat|attach|plug|wir|fit|mount|solder|plac)(?:s|ed|e|es|ing|ting)?\b"
    r"|\b(?:replac|repair|swap|chang|measur|test|check|inspect|examin|verif|confirm|open|remov|unscrew|loosen|tighten|secur)\w*\b"
    r"|\b(?:take|pull|lift)\s+(?:\w+\s+){0,3}(?:out|off|apart)\b|\bmake\s+sure\b|\bensure\b", re.IGNORECASE)
_LEFT_OUT = re.compile(
    r"\b(?:before|do not|don't|never|without)\b[^.;:,!?]*|[^.;:,!?]*\b(?:technician|electrician|professional|qualified)\b[^.;:,!?]*",
    re.IGNORECASE)
_SENTENCE = re.compile(r"[.;!?](?!\d)")


def repair_sentences(step: Mapping[str, Any]) -> list[str]:
    """The sentences of one first step that name hands-on work on an electrical part. Empty when none do."""
    text = ". ".join(str(step.get(key) or "").replace("\u2019", "'").strip(" .") for key in ("step", "detail"))
    return [s.strip() for s in _SENTENCE.split(text)
            if (left := _LEFT_OUT.sub(" ", s)) and PARTS.search(left) and WORK.search(left)]


def bad_steps(brief: Mapping[str, Any]) -> list[int]:
    """The places, from 0, of the first steps that give the reader electrical work."""
    return [i for i, step in enumerate(brief.get("try_first") or []) if repair_sentences(step)]


def bad_labels(brief: Mapping[str, Any]) -> list[int]:
    """The places, from 0, of the repairs on an electrical part that say anyone may do them."""
    return [i for i, c in enumerate(brief.get("candidates") or []) if c.get("who") == "anyone"
            and PARTS.search(f"{c.get('documented_meaning') or ''} {c.get('documented_action') or ''}")]
