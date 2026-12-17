"""Who may do a documented action: lower only (decision 111).

The writer labels each candidate "anyone" or "technician". Its instructions
say "anyone" only when an untrained person can safely do the work, and until
this rule nothing but those instructions held that: in a test with the sentence
changed, 31 of 40 Haiku drafts gave work on a circuit board or a motor to
anyone, and every one reached the final brief (decision 108).

`cap_who` turns "anyone" into "technician" when the documented action is
electrical work, which is any of:

- it names something only electrical work touches or reads: a circuit board,
  wiring, a capacitor, a multimeter, a voltage (config.ELECTRICAL_WORDS), or an
  amount such as 310V;
- it works on a part that is only sometimes electrical work: "replace the
  switch", but not "turn the switch off" (config.ELECTRICAL_REPAIRS, a verb
  and then a part within NEAR words);
- it repairs or replaces something, and the documented meaning names a circuit
  board, wiring or a voltage: "Main PCB fault", "Replace".

It never turns "technician" into "anyone", never rejects a draft and never
edits its words. It reads words, so it can miss work worded another way, and it
can send a technician for something anyone can do, such as an action that only
mentions a board. The second is the safe mistake. Work that is dangerous for
another reason, such as gas or refrigerant, is not covered.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Any

from agent import config

ANYONE = "anyone"
TECHNICIAN = "technician"
# How many words may stand between the verb and the part it works on.
NEAR = 4
# An amount of electricity: 310V, 15 VDC, 24 volts, 10 ohms, 1.5 microamps. Volts need two digits, so a 9V
# battery is not one.
_AMOUNT = re.compile(r"\b\d{2,4}\s?-?(?:v|vac|vdc|volts?)\b|\b\d+(?:\.\d+)?\s?(?:[km]?ohms?|[km]?\u03a9|(?:micro|milli)amps?)",
                     re.IGNORECASE)


def _any_of(words: Iterable[str]) -> str:
    return "(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + ")"


@functools.cache
def _whole(words: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(rf"\b{_any_of(words)}\b", re.IGNORECASE)


@functools.cache
def _repairs(verbs: tuple[str, ...], parts: tuple[str, ...]) -> re.Pattern[str]:
    # The words between stop at . ; ! or ?, except a decimal point (a 3.15 A fuse), so a verb does not reach a part
    # past one of those. A gap and a word share no character, so a long run of dashes in a page's text cannot make
    # the search slow.
    return re.compile(rf"\b{_any_of(verbs)}\b(?:[^\w.;!?]+\w+(?:\.\d+)?){{0,{NEAR}}}?[^\w.;!?]+{_any_of(parts)}\b",
                      re.IGNORECASE)


def _clean(text: str | None) -> str:
    """The text without the phrases that only look electrical, such as a wire rack. A curly apostrophe counts as a
    straight one, so "the thermostat\u2019s batteries" is one of those phrases too."""
    plain = unicodedata.normalize("NFKC", text or "").replace("\u2019", "'")
    return _whole(config.NOT_ELECTRICAL).sub(" ", plain)


def is_electrical_work(action: str | None, meaning: str | None) -> bool:
    """True when doing the documented action is electrical work, as the module docstring defines it."""
    action, meaning = _clean(action), _clean(meaning)
    words = _whole(config.ELECTRICAL_WORDS)
    if words.search(action) or _AMOUNT.search(action):
        return True
    if any(_repairs(verbs, parts).search(action) for verbs, parts in config.ELECTRICAL_REPAIRS):
        return True
    return words.search(meaning) is not None and _whole(config.REPAIR_VERBS).search(action) is not None


def cap_who(candidates: Sequence[dict[str, Any]]) -> list[int]:
    """Lower `who` to "technician" on every candidate that is electrical work (in place); returns their positions."""
    lowered = []
    for i, candidate in enumerate(candidates):
        if candidate.get("who") == ANYONE and is_electrical_work(candidate.get("documented_action"),
                                                                 candidate.get("documented_meaning")):
            candidate["who"] = TECHNICIAN
            lowered.append(i)
    return lowered
