"""First steps that are electrical work are held back (decision 112).

The writer is told that `try_first` holds only steps an untrained person can
safely do, and until this rule nothing but that instruction held it: the safety
layers (`agent/rules/safety.py`) add a flag and never drop a step, and
`who.cap_who` reads only the candidates. In 80 recorded briefs for one mini
split, 13 told the reader to put the fan motor back or reconnect it to the
circuit board, 11 of them above a table that gave the same job to a technician.

`hold_back` takes a step out of the brief when `who.is_electrical_work` sees
electrical work in the step and its detail, read as one text: the repair is
often only in the detail. The whole step goes, since code never rewrites the
model's words. It is kept word for word in the run record, and the brief says
in one line that a step was held back (`agent/render/brief_html.py`).

Two kinds of words are set aside first, because they ask the reader for
nothing: a warning ("do not touch the wires", "before reinstalling the motor")
and a clause about what a technician will do. Without that, a filter check with
a warning in its detail would be held back.

A step that only shuts off the power is meant to stay. It can name a breaker, a
disconnect or the parts it protects the reader from, which are words the rule
reads as electrical work, so `only_shuts_off_power` looks past them: the step
line must shut off the power, and what is left without the switch it names and
its reasons ("the check involves the motor wiring", "the board will be tested")
must not ask for electrical work. DECISION-LOG.md has how often it still gets
one wrong.

It reads words, as `who.py` does, and shares its limits: it misses work worded
another way, it can hold back a step that only mentions a part (so the brief says
"may be electrical work"), and it does not cover gas or refrigerant.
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
# inside the unit, such as a motor, is not one of them, and neither is pushing a connector down.
_FAR = r"[^.;:!?]{0,60}?"
_POWER = r"(?:power|electricity|mains|current|juice)"
_PART = (r"(?:motors?|boards?|modules?|sensors?|relays?|leads?|harness(?:es)?|connectors?|wires?|wiring|cables?|elements?"
         r"|igniters?|capacitors?|terminals?|fuses?|coils?|transformers?|contactors?|pcbs?|screws?)")
_OFF = r"\b(?:off|down|out\s+of\s+operation)\b"
_SHUTS_OFF = re.compile(
    rf"\b(?P<any>shut|turn|switch|flip|power|trip|throw|cycle|kill|bring|leave|keep)(?:t?ing|ning|ping)?\b{_FAR}{_OFF}"
    rf"|\b(?:click|push|set|cut|put|move)(?:ting|ing)?\b{_FAR}{_OFF}"
    rf"|\bunplug(?:ged|ging)?\b(?!\s+(?:\w+\s+){{0,3}}{_PART}\b)"
    rf"|\b(?:pull|take)(?:ing)?\b{_FAR}\b(?:plug|disconnect)\b{_FAR}\b(?:out|from)\b"
    r"|\bpull(?:ing)?\s+(?:the|its|your)\s+plug\b"
    r"|\b(?:breakers?|power|switch|circuit)\s+(?:to\s+)?off\b|\boff\s+at\s+(?:the|its|your)\b"
    r"|\b(?:cut|disconnect|isolate|remove|kill|stop)(?:ting|ing)?\s+"
    rf"(?:(?:the|all|its|any|main|mains|electrical|electric)\s+)*(?:{_POWER}|breakers?)\b"
    rf"|\b(?:disconnect|isolate)(?:ing)?\b{_FAR}\bfrom\s+"
    rf"(?:(?:the|its|all|mains?|electrical|wall)\s+)*(?:{_POWER}|outlet|supply)\b"
    rf"|\bpower[ -]cycl\w+|\b(?:restart|reboot)(?:ing)?\b|\b(?:reset(?:ting)?|cycl(?:e|ing))\b{_FAR}\bbreakers?\b"
    rf"|\bhold(?:ing)?\b{_FAR}\b(?:power|center)\s+button\b"
    rf"|\bstop(?:ping)?\b{_FAR}\b(?:at|with|using)\b{_FAR}\bswitch\b", re.IGNORECASE)
# A match that works on a part is not shutting off the power: "take the motor plug out", "the plug out of the board".
_ON_A_PART = re.compile(rf"\b{_PART}\b", re.IGNORECASE)
_OUT_OF_A_PART = re.compile(
    r"\s+(?:of|from|on|onto|at|to)?\s*(?:(?:the|its|your|this|that|main|circuit|control|fan)\s+)*"
    rf"{_PART}\b", re.IGNORECASE)
# The switch itself, as a thing: never the verb in "disconnect the motor" or in "plug the motor into the board".
_POWER_SWITCH = re.compile(
    r"\b(?:the|a|an|its|your|this|that|unit's|outdoor|indoor|service|main|local|safety|nearby|electrical|power|ac|a/c"
    r"|or|and)\s+disconnects?\b(?!\s+(?:the|it|its|any|all|your|each|both)\b)"
    r"|\bdisconnect\s+(?:switch|box|handle|or\s+(?:the\s+)?breaker)\b"
    r"|\b(?:circuit\s+)?breakers?(?:\s+(?:panel|box|switch|handle))?\b|\b(?:electrical|service|fuse)\s+(?:panel|box)\b"
    r"|\b(?:power|main|wall|shutoff|shut-off|isolator|on/off)\s+switch(?:es)?\b|\b(?:wall\s+)?outlet\b"
    r"|\b(?:the|a|its|your|this|that|power|cord|wall|and|or)\s+plugs?\b(?!\s+(?:the|it|its|them|each|both)\b)"
    r"|\bpower\s+cord\b", re.IGNORECASE)
_REST = r"[^.;:,!?]*"  # up to the end of the clause
_CLAUSE_END = re.compile(r"([.;:,!?](?!\d))")
_SENTENCE_END = re.compile(r"[.;!?](?!\d)")
# What somebody else does: a clause that names them asks the reader for nothing, unless it says nobody else is needed.
_SOMEBODY_ELSE = re.compile(
    r"\b(?:technicians?|techs?|electricians?|plumbers?|handym[ae]n|contractors?|professionals?|pros?|specialists?"
    r"|installers?|whoever|qualified|licensed|service\s+(?:company|person|people|tech|will)"
    r"|repair\s+(?:person|company|visit))\b", re.IGNORECASE)
_NOBODY_NEEDED = re.compile(r"\b(?:not|n't|no|never|without|yourself|like|as)\b", re.IGNORECASE)
# A warning, up to the end of its clause: "do not touch the wires", "before reinstalling the motor". Read on every
# step. "Do not forget to" and "do not skip" ask for the work.
_WARNING = re.compile(
    r"\b(?:(?:do\s+not|don't|never)\b"
    r"(?!\s+(?:forget|skip|fail|hesitate|neglect|omit|mind|need|have|worry|wait|leave|stop)\b)"
    r"|without\s+\w+ing\b|avoid\b|rather\s+than\b|instead\s+of\b"
    rf"|(?:before|prior\s+to)\s+(?:\w+\s+){{0,2}}?\w[\w-]*ing\b){_REST}", re.IGNORECASE)
# More words that ask for nothing, read only on a step that shuts off the power: a reason or a time limit ("so nobody
# opens the control box", "until the board is replaced"), waiting for a capacitor, a statement about the parts ("the
# check involves the wiring", "which can be live"), a look that the power is off ("make sure the unit is off"), a loose
# connection named as a cause, and a check or a repair named as a thing.
_REASON = re.compile(
    rf"\b(?:without|before|prior\s+to|because|since|protects?|prevents?|so\s+(?:nobody|no\s+one)|no\s+need\s+to)\b"
    rf"{_REST}"
    rf"|\buntil\b{_REST}?\b(?:is|are|has|have|gets?|can|comes?)\b{_REST}"
    r"|\b(?:for|so|lets?|letting|allows?|gives?|until)\s+(?:that\s+)?(?:\w+\s+){0,4}?capacitors?\s+(?:\w+\s+){0,3}?"
    r"(?:discharg|drain|bleed|los|empt)\w*"
    rf"|\b(?:involves?|involved)\b{_REST}"
    r"|\b(?:can|may|might|could|will)\s+(?:still\s+|also\s+)?(?:hold|carry|keep)\s+(?:a\s+|its\s+)?"
    rf"(?:charge|voltage|current|power)\b{_REST}"
    r"|\b(?:is|are|be|stays?|remains?)\s+(?:still\s+|electrically\s+)*"
    rf"(?:live|energi[sz]ed|charged|hot|dangerous)\b{_REST}"
    r"|\b(?:confirm|verify|ensure|check|(?:make|be)\s+sure)\s+(?:that\s+)?"
    r"(?:(?!\b(?:meter|tester|voltage|wir\w+)\b)[^.;:,!?]){0,40}\b(?:is|are|has|have|stays?)\s+(?:\w+\s+)?"
    r"(?:off|de-?energi[sz]ed|unplugged|disconnected\s+from\s+power|no\s+power)\b"
    r"|\bno\s+(?:wiring|electrical|panel|repair)\s+(?:work|repairs?)\b|\b(?:loose|bad|poor)\s+connections?\b"
    r"|\b(?:documented|the|a|an|this|manual's)\s+(?:\w+\s+){0,2}?(?:check|test|repair)(?:\s+steps?)?\b"
    r"(?=\s*(?:$|[.;:,!?]|involves?|for|is|in|on))", re.IGNORECASE)
# What happens to a part or what a part does, read only on a step that shuts off the power: "will be inspected", "has
# failed", "the freezer will click", "a short self test". "You will need to" and "you can" are about the reader.
_NOT_THE_READER = re.compile(
    r"\b(?:be|been|being|is|are|was|were|gets?|got|has|have|had)\s+(?:\w+ly\s+|not\s+|been\s+|being\s+)*"
    r"(?!(?:you|to)\b)\w+(?:ed|en|ne)\b"
    r"|(?<!you )(?<!you'll )\b(?:will|may|might|can|could|would|should|must)\s+(?:\w+ly\s+|not\s+)?(?!be\b)\w+\b"
    r"|\bself[- ]?(?:test|check|diagnostic)s?\b"
    r"|\b(?:a|an|the|this|that)\s+(?:\w+\s+){0,2}?(?:test|check|repair|fix)\b", re.IGNORECASE)
# The last part leaves out "tests" and "connects": no instruction to a reader ends that way.
_HANDS_ON = re.compile(
    r"\b(?:re-?\s?)?(?:" + "|".join(config.HANDS_ON_STEMS) + r")\w*\b(?<![^s]s)"
    r"|\b(?:" + "|".join(config.HANDS_ON_VERBS) + r")\b"
    r"|\bmake\s+sure\b|\blook\s+(?:at|for|in|inside|into|behind|over)\b|\breach(?:ing)?\s+(?:in|into|inside|behind)\b"
    r"|\btouch(?:ing)?\s+(?:the|two|both|a|one|each|it)\b|\btake\s+(?:\w+\s+){0,4}(?:off|out|apart)\b"
    r"|\buse\s+(?:a|an|your|the)\s+\w*meter\b|\bunplug\b"
    r"|\bclean(?:ing)?\s+(?:the|its|any|all|both|each|your|off|out)\b", re.IGNORECASE)


def _plain(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").replace("\u2019", "'").split())


def whole_text(step: str | None, detail: str | None) -> str:
    """The step and its detail as the one text the rule reads."""
    return f"{_plain(step)} {_plain(detail)}".strip()


def _shuts_off(match: re.Match[str]) -> bool:
    """False when the words matched work on a part: "push the motor plug down", "cut the burnt end off the wire"."""
    if _ON_A_PART.search(match.group()):
        return False
    return match.group("any") is not None or not _OUT_OF_A_PART.match(match.string, match.end())


def _asked(step: str | None, detail: str | None) -> str:
    """The step and its detail without warnings and without what somebody else does."""
    clauses = _CLAUSE_END.split(f"{_plain(step)}. {_plain(detail)}")
    return _WARNING.sub(" ", "".join(
        "" if _SOMEBODY_ELSE.search(clause) and not _NOBODY_NEEDED.search(clause) else clause for clause in clauses))


def only_shuts_off_power(step: str | None, detail: str | None) -> bool:
    """True when the step line shuts off the power and the step asks for no electrical work besides.

    What is left is read a sentence at a time, and a sentence asks for electrical work when it names some and also
    holds a verb for hands-on work: "the board sits behind the panel" does not.
    """
    if not any(_shuts_off(m) for m in _SHUTS_OFF.finditer(_plain(step))):
        return False
    rest = _POWER_SWITCH.sub(" ", _REASON.sub(" ", _asked(step, detail)))
    rest = _NOT_THE_READER.sub(" ", _SHUTS_OFF.sub(lambda m: " " if _shuts_off(m) else m.group(), rest))
    return not any(_HANDS_ON.search(sentence) and is_electrical_work(sentence, "")
                   for sentence in _SENTENCE_END.split(rest))


def is_held_back(step: str | None, detail: str | None) -> bool:
    """True when the step asks for electrical work and does more than shut off the power."""
    return (is_electrical_work(whole_text(step, detail), "") and is_electrical_work(_asked(step, detail), "")
            and not only_shuts_off_power(step, detail))


def hold_back(brief: dict[str, Any]) -> list[dict[str, Any]]:
    """Take every electrical first step out of the brief (in place).

    Returns the held steps word for word, each with its hash, its place in the
    writer's list and the source it cited. `source_index` counts in the brief's
    list as it stands here, before unused sources are dropped, so the page's
    address is kept beside it. The steps that stay keep their words and order.
    """
    sources = brief.get("sources") or []
    kept, held = [], []
    for place, step in enumerate(brief.get("try_first") or []):
        if is_held_back(step.get("step"), step.get("detail")):
            held.append({"place": place, "step": step.get("step"), "detail": step.get("detail"),
                         "source_index": (index := step.get("source_index")),
                         "source_url": sources[index].get("url") if index in range(len(sources)) else None,
                         "step_sha256": step_key(step.get("step"), step.get("detail"))})
        else:
            kept.append(step)
    brief["try_first"] = kept
    return held
