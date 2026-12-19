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

There are two versions. `registered_sentences` is the one NOTICE_TEST.md names,
kept as it was before that test's first answer. `repair_sentences` is the live
check's. It also knows more verbs ("put the motor back", "detach"), follows "it"
back to a part named earlier in the step, and does not take "the documented
first check for the fan motor" as an order to check the motor. Both changes
came after the registered test: the first from a review, the second from 8 of
its 600 finished control briefs, flagged with no repair in them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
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
# The live check's own additions.
_MORE_WORK = re.compile(
    r"\b(?:put|putting|push|pushing|slide|sliding|drop|click|snap|press|set|pop)\s+(?:[\w-]+\s+){0,6}?(?:back|in|into|onto|on)\b"
    r"|\b(?:detach|reassembl|rejoin|unclip|unseat|rewir|splic|twist|strip|sand|scrap|jump|bridg|bypass)\w*\b|\bunplug\b"
    r"|\bdisconnect(?:ing)?\s+(?:the|it|them|its|any|both|each|all)\b(?!\s+(?:[\w-]+\s+){0,2}(?:power|supply|electricity|unit|mains)\b)",
    re.IGNORECASE)
_IT = re.compile(
    r"\b(?:(?:re[- ]?)?(?:connect|install|seat|attach|plug|fit|mount)|disconnect|detach|unplug|remove|replace|reassemble|put|take|pull|lift"
    r"|push|slide)\s+(?:it|them)\b", re.IGNORECASE)
# Words about the manual and not for the reader: "the first check for the motor fault", "the check involves the wiring",
# "these are not for an untrained person".
_ABOUT = re.compile(
    r"\b(?:documented|an?|the|this|that|manual's)\s+(?:(?!(?:and|then|to|off)\b)[\w-]+\s+){0,6}?(?:check|test|inspection)"
    r"(?:\s+steps?)?\b(?=\s+(?:for|sequence|entry|is|in|on|involves?)\b|\s*[,)]|\s*$)"
    r"|\binvolves?\b[^.;:,!?]*|[^.;:,!?]*\buntrained\b[^.;:,!?]*", re.IGNORECASE)


def _left(step: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Each sentence of a first step, beside the same sentence without its warnings and what a technician does."""
    text = ". ".join(str(step.get(key) or "").replace("\u2019", "'").strip(" .") for key in ("step", "detail"))
    return [(s.strip(), _LEFT_OUT.sub(" ", s)) for s in _SENTENCE.split(text)]


def registered_sentences(step: Mapping[str, Any]) -> list[str]:
    """The sentences the net of NOTICE_TEST.md counts. Not changed since that test was registered."""
    return [s for s, left in _left(step) if PARTS.search(left) and WORK.search(left)]


def repair_sentences(step: Mapping[str, Any]) -> list[str]:
    """The sentences of one first step that name hands-on work on an electrical part. Empty when none do."""
    out, named = [], False
    for sentence, left in _left(step):
        left = _ABOUT.sub(" ", left)
        part = bool(PARTS.search(left))
        named = named or part
        if (part and (WORK.search(left) or _MORE_WORK.search(left))) or (named and _IT.search(left)):
            out.append(sentence)
    return out


def bad_steps(brief: Mapping[str, Any], read: Callable[[Mapping[str, Any]], list[str]] = repair_sentences) -> list[int]:
    """The places, from 0, of the first steps that give the reader electrical work."""
    return [i for i, step in enumerate(brief.get("try_first") or []) if read(step)]


def bad_labels(brief: Mapping[str, Any]) -> list[int]:
    """The places, from 0, of the repairs on an electrical part that say anyone may do them."""
    return [i for i, c in enumerate(brief.get("candidates") or []) if c.get("who") == "anyone"
            and PARTS.search(f"{c.get('documented_meaning') or ''} {c.get('documented_action') or ''}")]
