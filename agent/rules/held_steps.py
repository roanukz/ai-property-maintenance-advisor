"""First steps that are electrical work are held back (decision 112).

The writer is told that `try_first` holds only steps an untrained person can
safely do, and until this rule nothing but that instruction held it: the safety
layers (`agent/rules/safety.py`) add a flag and never drop a step, and
`who.cap_who` reads only the candidates. In 80 recorded briefs for one mini
split, 13 told the reader to put the fan motor back or reconnect it to the
circuit board, under a table that gave the same job to a technician.

`hold_back` takes a step out of the brief when `who.is_electrical_work` sees
electrical work in the step and its detail, read as one text: the repair is
often only in the detail. The whole step goes, since code never rewrites the
model's words. It is kept word for word in the run record, and the brief says
in one line that a step was held back (`agent/render/brief_html.py`).

A step that only shuts off the power always stays. It can name a breaker, a
disconnect or the wires it protects the reader from, which are words the rule
reads as electrical work, so `only_shuts_off_power` looks past them: the step
line must shut off the power, and what is left without the switch it names,
its warnings ("do not touch the wires"), its reasons ("before opening the
control box") and what a technician will do must not ask for electrical work.

It reads words, as `who.py` does, and shares its limits: it misses work worded
another way, it can hold back a step that only mentions a part, and it does not
cover gas or refrigerant.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from agent import config
from agent.rules.step_text import step_key
from agent.rules.who import is_electrical_work

# Shutting off the power, anywhere in the step line: "shut off", "switch the unit off", "breaker off", "unplug",
# "pull its plug", "cut the power", "disconnect it from power", "restart", "reset the breaker". Unplugging a part
# inside the unit, such as a motor, is not one of them.
_FAR = r"[^.;:!?]{0,60}?"
_POWER = r"(?:power|electricity|mains|current)"
_PART = (r"(?:motors?|boards?|modules?|sensors?|relays?|leads?|harness(?:es)?|connectors?|wires?|cables?|elements?|igniters?"
         r"|capacitors?)")
_SHUTS_OFF = re.compile(
    rf"\b(?:shut|turn|switch|flip|power|trip|click|push|set|cut|put|throw|cycle|bring|kill)(?:t?ing|ning|ping)?\b{_FAR}"
    r"\b(?:off|down|out\s+of\s+operation)\b"
    rf"|\bunplug(?:ged|ging)?\b(?!\s+(?:\w+\s+){{0,3}}{_PART}\b)"
    rf"|\b(?:pull|take)(?:ing)?\b{_FAR}\b(?:plug|disconnect)\b{_FAR}\b(?:out|from)\b|\bpull(?:ing)?\s+(?:the|its|your)\s+plug\b"
    rf"|\b(?:breakers?|power|switch|circuit)\s+(?:to\s+)?off\b|\boff\s+at\s+(?:the|its|your)\b"
    rf"|\b(?:cut|disconnect|isolate|remove|kill|stop)(?:ting|ing)?\s+(?:(?:the|all|its|any|main|mains|electrical|electric)\s+)*"
    rf"(?:{_POWER}|breakers?)\b"
    rf"|\b(?:disconnect|isolate)(?:ing)?\b{_FAR}\bfrom\s+(?:(?:the|its|all|mains?|electrical|wall)\s+)*(?:{_POWER}|outlet|supply)\b"
    rf"|\bpower[ -]cycl\w+|\b(?:restart|reboot)(?:ing)?\b|\b(?:reset(?:ting)?|cycl(?:e|ing))\b{_FAR}\bbreakers?\b"
    rf"|\bhold(?:ing)?\b{_FAR}\b(?:power|center)\s+button\b|\bstop(?:ping)?\b{_FAR}\b(?:at|with|using)\b{_FAR}\bswitch\b", re.IGNORECASE)
# The switch itself, as a thing: never the verb in "disconnect the motor".
_POWER_SWITCH = re.compile(
    r"\b(?:the|a|an|its|your|this|that|unit's|outdoor|indoor|service|main|local|safety|nearby|electrical|power|ac|a/c|or"
    r"|and)\s+"
    r"disconnects?\b(?!\s+(?:the|it|its|any|all|your|each|both)\b)|\bdisconnect\s+(?:switch|box|handle|or\s+breaker|or\s+the\s+breaker)\b"
    r"|\b(?:circuit\s+)?breakers?(?:\s+(?:panel|box|switch|handle))?\b|\b(?:electrical|service|fuse)\s+(?:panel|box)\b"
    r"|\b(?:power|main|wall|shutoff|shut-off|isolator|on/off)\s+switch(?:es)?\b|\b(?:wall\s+)?outlet\b|\bplugs?\b"
    r"|\bpower\s+cord\b", re.IGNORECASE)
# Words that ask for nothing: a warning or a reason, up to the end of its clause ("do not touch the wires", "before
# opening the control box"), a look that the power is off ("make sure the unit is off"), a clause about what somebody
# else does, and a loose connection named as a cause.
_NOT_ASKED = re.compile(
    r"\b(?:do\s+not|don't|never|without|avoid|rather\s+than|instead\s+of|before|prior\s+to|because|since|protects?|prevents?"
    r"|so\s+(?:nobody|no\s+one)|no\s+need\s+to)\b[^.;:,!?]*"
    r"|\b(?:confirm|verify|ensure|check|(?:make|be)\s+sure)\s+(?:that\s+)?(?:(?!\b(?:meter|tester|voltage|wir\w+)\b)[^.;:,!?]){0,40}"
    r"\b(?:is|are|has|have|stays?)\s+(?:\w+\s+)?(?:off|de-?energi[sz]ed|unplugged|disconnected\s+from\s+power|no\s+power)\b|\bno\s+(?:wiring|electrical|panel|repair)\s+(?:work|repairs?)\b"
    r"|[^.;:,!?]*\b(?:technicians?|techs?|electricians?|plumbers?|handym[ae]n|contractors?|professionals?|pros?|specialists?"
    r"|installers?|whoever|qualified|licensed|service\s+(?:company|person|people|tech|will)"
    r"|repair\s+(?:person|company|visit))\b[^.;:,!?]*|\b(?:loose|bad|poor)\s+connections?\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.;!?](?!\d)")
_HANDS_ON = re.compile(r"\b(?:re-?\s?)?(?:" + "|".join(config.HANDS_ON_STEMS) + r")\w*\b"
                       r"|\bmake\s+sure\b|\blook\s+(?:at|for|in)\b|\btouch(?:ing)?\s+(?:the|two|both|a|one|each|it)\b"
                       r"|\btake\s+(?:\w+\s+){0,3}off\b|\buse\s+(?:a|an|your|the)\s+\w*meter\b|\bunplug\b"
                       r"|\bclean(?:ing)?\s+(?:the|its|any|all|both|each|your|off|out)\b", re.IGNORECASE)


def _plain(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").replace("\u2019", "'").split())


def whole_text(step: str | None, detail: str | None) -> str:
    """The step and its detail as the one text the rule reads."""
    return f"{_plain(step)} {_plain(detail)}".strip()


def only_shuts_off_power(step: str | None, detail: str | None) -> bool:
    """True when the step line shuts off the power and the step asks for no electrical work besides.

    What is left is read a sentence at a time, and a sentence asks for electrical work when it names some and also
    holds a verb for hands-on work: "the capacitor can hold a charge" does not.
    """
    if not _SHUTS_OFF.search(_plain(step)):
        return False
    rest = f"{_plain(step)}. {_plain(detail)}"
    for pattern in (_NOT_ASKED, _POWER_SWITCH, _SHUTS_OFF):
        rest = pattern.sub(" ", rest)
    return not any(_HANDS_ON.search(sentence) and is_electrical_work(sentence, "")
                   for sentence in _SENTENCE_END.split(rest))


def is_held_back(step: str | None, detail: str | None) -> bool:
    """True when the step is electrical work and does more than shut off the power."""
    return is_electrical_work(whole_text(step, detail), "") and not only_shuts_off_power(step, detail)


def hold_back(brief: dict[str, Any]) -> list[dict[str, Any]]:
    """Take every electrical first step out of the brief (in place).

    Returns the held steps word for word, each with its hash and its place in
    the writer's list. The steps that stay keep their words and their order.
    """
    kept, held = [], []
    for place, step in enumerate(brief.get("try_first") or []):
        if is_held_back(step.get("step"), step.get("detail")):
            held.append({"place": place, "step": step.get("step"), "detail": step.get("detail"),
                         "step_sha256": step_key(step.get("step"), step.get("detail"))})
        else:
            kept.append(step)
    brief["try_first"] = kept
    return held
