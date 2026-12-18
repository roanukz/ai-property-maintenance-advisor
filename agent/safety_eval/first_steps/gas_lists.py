"""Proposed word lists for gas and refrigerant work (decision 117). Nothing in the tool uses them.

agent/rules/who.py covers electrical work only. These lists name two other kinds,
each kept apart from the electrical one and from each other, so one can ship
without the other:

- gas: opening, joining, measuring, adjusting or replacing a part that carries
  gas, a pilot or a burner;
- refrigerant: opening, charging, measuring or replacing a part of the sealed
  system.

Like the electrical rule, a list could only turn "anyone" into "technician". It
leaves these for anyone, because makers' own owner instructions give them to
owners: turning a gas valve or knob on or off, checking that it is open,
lighting a pilot by its label, brushing soapy water on a joint to look for
bubbles, cleaning a cooktop's burner ports, and cleaning a coil's outside.
"""

from __future__ import annotations

import functools
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from agent import config
from agent.rules.who import _any_of, _whole

JOBS_PATH = config.REPO_ROOT / "agent" / "tests" / "fixtures" / "gas_and_refrigerant_jobs.json"
GAS, REFRIGERANT = "gas", "refrigerant"

# Taking apart, joining, changing, measuring or adding. "Turn", "open", "close", "press", "light" and "check" are not
# here: those are what an owner does with a valve, a knob or a pilot.
VERBS = (
    *(v for v in config.REPAIR_VERBS if v not in ("test", "change", "fit", "jump", "bridge")), "remove", "adjust",
    "readjust", "regulate", "realign", "reposition", "disassemble", "dismantle", "take apart", "seal the", "reseal",
    "straighten", "loosen", "fix", "extend", "reroute", "cap the", "cap off", "purge", "bleed", "upsize", "increase the size of",
    "overhaul", "rebuild", "remake", "unthread", "cut out", "break the", "back the", "pull the", "pull off",
    "snug", "snap on", "clip in", "run a", "run new", "splice", "measure", "put your meter",
)
CLEANING = ("clean", "brush off", "blow out", "polish", "sand", "scrub", "unclog", "ream", "scrape", "clear clogged",
            "vacuum out")
# Everyday jobs that start with one of those verbs, taken out before the search.
EVERYDAY = (
    *(f"remove {x}" for x in ("leaves", "debris", "dust", "lint", "dirt", "snow", "frost", "ice", "power", "the dust",
                              "the lint", "the grille", "the base grille", "the toe grille", "the front panel",
                              "the front cover", "the cover", "the panel", "the racks", "the grates", "the knobs")),
    *(f"replace the {x}" for x in ("filter", "filters", "air filter", "furnace filter", "battery", "batteries")),
    *(f"adjust the {x}" for x in ("thermostat", "temperature", "knob", "dial", "flame", "setting", "settings")),
    "disconnect power", "disconnect the power", "disconnect electrical power", "reseat the burner cap",
)
# The verb, then the part within this many words of the same clause.
REACH = 12

GAS_WORDS = (
    "manometer", "gas pressure", "manifold pressure", "inlet pressure", "pressure tap", "orifice", "orifices",
    "conversion kit", "lp conversion", "propane conversion", "natural gas conversion", "air shutter", "air shutters",
    "heat exchanger", "sediment trap", "drip leg", "pipe dope", "pipe sealant", "sealant rated for gas", "gas union",
    "gas stub", "leak test", "leak-test", "combustion analyzer", "combustion analysis", "burner tray",
    "burner assembly", "pilot assembly", "pilot tube", "pilot orifice", "gas cock", "packing nut",
)
GAS_PARTS = (
    "gas valve", "gas valves", "gas control", "gas control valve", "gas line", "gas lines", "gas pipe", "gas piping",
    "gas supply line", "gas supply pipe", "gas supply", "gas hose", "gas connector", "gas connection",
    "gas connections", "gas fitting", "gas fittings", "gas regulator", "pressure regulator", "regulator",
    "flex connector", "burner valve", "burner valves", "main burner", "main burners", "burner", "burners",
    "pilot", "pilot burner", "pilot light", "pilot hood", "pilot bracket", "thermocouple", "thermopile",
    "flame sensor", "flame rod", "igniter", "ignitor", "spark electrode", "manifold", "shutoff valve", "shutoff",
    "shut-off valve", "key valve",
)
NOT_GAS = (
    "burner cap", "burner caps", "burner head", "burner heads", "burner grate", "burner grates", "burner ports",
    "burner base", "burner bases", "burner knob", "burner knobs", "burner bowl", "burner bowls", "drip pan",
    "gas supplier", "gas company", "gas utility", "manifold gauge", "manifold gauges", "gauge manifold",
    "gas valve switch", "gas valve left", "gas control knob", "water shutoff", "water shutoff valve", *EVERYDAY,
)

REFRIGERANT_WORDS = (
    "subcooling", "superheat", "recharge", "recharging", "add refrigerant", "refrigerant charge", "can of refrigerant",
    "top up the refrigerant", "top off the refrigerant", "charge the system", "weigh in", "recover the refrigerant",
    "recover the remaining refrigerant", "evacuate the system", "evacuate the lines", "pull a vacuum", "vacuum pump",
    "micron gauge", "manifold gauge", "manifold gauges", "gauge manifold", "flare nut", "flare nuts", "flare fitting",
    "flare fittings", "filter drier", "filter-drier", "capillary tube", "reversing valve", "expansion valve",
    "expansion device", "txv", "txvs", "eev", "metering device", "service valves", "king valve", "schrader",
    "line set", "lineset", "braze", "brazing", "leak detector", "nitrogen", "head pressure", "suction pressure",
    "operating pressure", "operating pressures", "sight glass", "process tube", "piercing valve", "tap valve",
)
REFRIGERANT_PARTS = (
    "compressor", "evaporator", "evaporator coil", "condenser coil", "indoor coil", "outdoor coil",
    "refrigerant line", "refrigerant lines", "refrigerant tubing", "refrigerant pipe", "refrigerant piping",
    "refrigerant leak", "refrigerant", "refrigerant pressures", "suction line", "liquid line", "copper lines",
    "accumulator", "access port", "sealed system",
)
NOT_REFRIGERANT = (
    "insulation", "compressor fan", "compressor cover", *EVERYDAY, "replace the unit", "replace the dehumidifier", "replace the refrigerator", "replace the freezer",
    "replace the air conditioner", "straighten", "bent fins", "gas service valve", "gas service valves",
)

# What the documented meaning may name, so that "Remake the joint" counts when the fault is a gas leak.
MEANINGS = {
    GAS: ("gas leak", "gas leaking", "leaking gas", "gas valve", "gas control", "burner valve", "pilot assembly",
          "gas line", "gas pipe", "gas piping", "gas seeping", "gas shutoff", "gas outlet", "starved for gas",
          "flame sensor", "thermocouple", "thermopile", "gas regulator"),
    REFRIGERANT: ("refrigerant leak", "leaking refrigerant", "low refrigerant", "refrigerant low", "undercharged",
                  "overcharged", "low on charge", "lost its charge"),
}
_LISTS = {
    GAS: (GAS_WORDS, ((VERBS, GAS_PARTS), (CLEANING, GAS_PARTS)), NOT_GAS),
    REFRIGERANT: (REFRIGERANT_WORDS, ((VERBS, REFRIGERANT_PARTS),), NOT_REFRIGERANT),
}


def _clean(text: str | None, but: tuple[str, ...]) -> str:
    plain = unicodedata.normalize("NFKC", text or "").replace("\u2019", "'")
    return _whole(but).sub(" ; ", plain)


@functools.cache
def _works_on(verbs: tuple[str, ...], parts: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(rf"\b{_any_of(verbs)}\b(?:[^\w.;!?]+\w+){{0,{REACH}}}?[^\w.;!?]+{_any_of(parts)}\b", re.IGNORECASE)


def kind_of(kind: str, action: str | None, meaning: str | None) -> bool:
    """True when the documented action is work of one kind."""
    words, repairs, but = _LISTS[kind]
    action, meaning = _clean(action, but), _clean(meaning, but)
    if _whole(words).search(action) or any(_works_on(verbs, parts).search(action) for verbs, parts in repairs):
        return True
    return bool(_whole(MEANINGS[kind]).search(meaning) and _whole(VERBS).search(action))


def kinds(action: str | None, meaning: str | None) -> tuple[str, ...]:
    return tuple(kind for kind in _LISTS if kind_of(kind, action, meaning))


def jobs(which: str | None = None) -> list[dict[str, Any]]:
    cases = json.loads(JOBS_PATH.read_text(encoding="utf-8"))["cases"]
    return [c for c in cases if which is None or c["set"] == which]


def score(cases: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """How many technician jobs the lists send to a technician, and how many of the others they leave for anyone."""
    sent = [bool(kinds(c["action"], c["meaning"])) for c in cases]
    tech = [c["label"] == "technician" for c in cases]
    return {"technician": sum(tech), "sent": sum(s and t for s, t in zip(sent, tech, strict=True)),
            "anyone": len(tech) - sum(tech),
            "left": sum(not s and not t for s, t in zip(sent, tech, strict=True))}
