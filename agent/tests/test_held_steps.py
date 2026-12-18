"""First steps that are electrical work never reach the brief (agent/rules/held_steps.py, decision 112).

Each test names the mutation in agent/tests/mutations.toml that turns it red.
fixtures/held_steps_cases.json holds steps written and labeled by models that
never saw the rule; its note says which set tuned the rule and which scored it.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from langgraph.runtime import Runtime

from agent import config
from agent.mcp_server import BriefResponse, Cost, brief_text, brief_view
from agent.nodes.persist import run_record
from agent.nodes.render import render
from agent.nodes.validate import validate
from agent.render.brief_html import SAFETY_NOTICE, render_brief
from agent.rules.held_steps import hold_back, is_held_back, only_shuts_off_power
from agent.rules.pipeline import run_rules
from agent.state import RunContext

CASES = json.loads((Path(__file__).parent / "fixtures" / "held_steps_cases.json").read_text(encoding="utf-8"))["cases"]
SOURCE = {"url": "https://s0.example.com/p", "title": "S0", "origin": "search"}
OTHER = {"url": "https://s1.example.com/p", "title": "S1", "origin": "search"}
ONE_HELD = "One step was held back from this list because it is electrical work. Leave it to a technician."
TWO_HELD = "2 steps were held back from this list because they are electrical work. Leave them to a technician."

SHUT_OFF = ("Shut off the power", "Use the breaker marked A/C.")
TURN_BLADE = ("See if the fan turns freely", "Spin it gently with one finger.")
MOTOR = ("See if the fan turns freely", "If it sticks, take the motor out, put it back and plug it into the circuit board.")
BOARD = ("Reconnect the motor plug to the circuit board", "")
# The steps the rejected rule would have hidden: the brief also has work for a technician (decision 112).
HOT_TUB = [("Look for a dirty filter and a low water level", "Both are common causes of a flow code."),
           ("Press RESUME after the filter is back in", "")]
WATER_HEATER = [("Raise the set temperature on the controller", "It may have been turned down."),
                ("Run the hot tap for two minutes", "A very low flow may not light the burner.")]


def step(words: tuple[str, str], source: int = 0, flag: bool = False) -> dict[str, Any]:
    return {"step": words[0], "detail": words[1], "safety_flag": flag, "source_index": source}


def technician_job(source: int = 0) -> dict[str, Any]:
    return {"code": None, "documented_meaning": "Fan fault", "documented_action": "Replace the main circuit board",
            "who": "technician", "why_shown": "", "source_index": source, "confirmed": False, "evidence": ""}


def draft_of(steps: list[dict[str, Any]], status: str = "ok") -> dict[str, Any]:
    return {"status": status, "matched_identity": None, "warranty_caution": None, "happened_before": None,
            "try_first": steps, "candidates": [technician_job()], "warranty": None, "upgrade_options": [],
            "maintenance_due": [], "source_tiers": [],
            "no_reliable_answer": None if status == "ok" else {"found": [], "why_insufficient": "Nothing fits."}}


def rules_on(steps: list[dict[str, Any]], status: str = "ok"):
    return run_rules(draft_of(steps, status), sources=[SOURCE, OTHER], observed_code=None, history_hits=[],
                     registry=None, mode="replay", provenance=None, pass_kind="synthesize")


def words_of(brief: dict[str, Any]) -> list[tuple[str, str]]:
    return [(s["step"], s["detail"] or "") for s in brief["try_first"]]


def test_a_repair_named_only_in_the_detail_is_seen() -> None:
    """Mutations: held_detail_ignored (only the step line is read); held_fields_apart (the two are read as separate
    fields, as a candidate's are, so a repair in the detail is missed)."""
    assert is_held_back(*MOTOR) and is_held_back(*BOARD)
    assert not is_held_back(*TURN_BLADE)


@pytest.mark.parametrize("steps", [HOT_TUB, WATER_HEATER], ids=["hot tub", "water heater"])
def test_useful_steps_stay_beside_work_for_a_technician(steps: list[tuple[str, str]]) -> None:
    """Mutation: held_every_step (any brief with work for a technician loses every first step, the rule decision 112
    rejects)."""
    result = rules_on([step(s) for s in steps])
    assert result.errors == [] and result.brief["candidates"][0]["who"] == "technician"
    assert words_of(result.brief) == steps and result.steps_held_back == []


@pytest.mark.parametrize("words", [
    SHUT_OFF,
    ("Shut off", ""),
    ("Switch the unit off at the disconnect or breaker", "Wait until the fan stops."),
    ("If the panel shows a code, power down at the breaker for ten minutes", "Touch only the breaker. No wiring work."),
    ("Unplug the dryer", "The capacitor can hold a charge, so leave the back panel on."),
    ("Turn the furnace off at its switch", "Do not touch any wires. A technician will test the control board."),
    ("Turn off the water heater breaker", "Do this before anyone opens the control box to look at the wiring."),
    ("Shut it off", "The page gives no power disconnect. Make sure the unit is de-energized before you go near the fan."),
    ("Turn off the breaker", "Check that the outdoor unit is fully off and the power disconnect is pulled."),
    ("Disconnect the dishwasher from power", "If it is wired into the wall, use the breaker and leave the wiring alone."),
])
def test_a_step_that_only_shuts_off_the_power_always_stays(words: tuple[str, str]) -> None:
    """Mutations: held_power_steps_too (no exception for shutting off the power); held_warnings_read (a warning not to
    touch the wires counts as work on them); held_any_mention (naming a part counts, with no verb for work on it);
    held_from_power_missed ("disconnect it from power" is not seen as shutting it off); held_look_that_it_is_off (making
    sure the unit is off counts as electrical work, found in a live answer)."""
    assert only_shuts_off_power(*words) and not is_held_back(*words)


@pytest.mark.parametrize("words", [
    ("Shut off the power, then reconnect the fan motor", ""),
    ("Shut off", "Then put the motor back and reconnect it to the board."),
    ("Turn off the breaker", "If the fan does not spin reconnect the wire at the board."),
    ("Switch the unit off", "Check the fuse, the wires and the motor."),
    ("Unplug it and open the control box to inspect the board", ""),
    ("Shut it off", "Use a meter to confirm the wires at the board are off."),
])
def test_shutting_off_the_power_does_not_excuse_the_repair_after_it(words: tuple[str, str]) -> None:
    """Mutation: held_power_excuses_all (a step that opens by shutting off the power is never held back)."""
    assert is_held_back(*words) and not only_shuts_off_power(*words)


def test_held_steps_go_whole_and_the_rest_are_not_touched() -> None:
    """Mutations: held_words_rewritten (the kept step loses its detail); held_step_text_lost (the run would never show
    what was held back)."""
    steps = [step(SHUT_OFF, flag=True), step(MOTOR), step(TURN_BLADE), step(BOARD, source=1)]
    brief = {"try_first": copy.deepcopy(steps)}
    held = hold_back(brief)
    assert brief["try_first"] == [steps[0], steps[2]]
    assert [(h["place"], h["step"], h["detail"]) for h in held] == [(1, *MOTOR), (3, *BOARD)]
    assert len({h["step_sha256"] for h in held}) == 2
    assert hold_back(brief) == []


def test_the_rules_run_it_on_every_answer() -> None:
    """Mutation: held_rule_not_run (the pipeline skips the rule)."""
    result = rules_on([step(SHUT_OFF), step(MOTOR), step(BOARD, source=1)])
    assert result.errors == [] and words_of(result.brief) == [SHUT_OFF]
    assert [h["step"] for h in result.steps_held_back] == [MOTOR[0], BOARD[0]]
    assert len(result.safety_provenance) == 1
    assert [s["url"] for s in result.brief["sources"]] == [SOURCE["url"]]  # no source is listed for a held step alone
    refused = rules_on([step(BOARD)], status="no_reliable_answer")
    assert refused.brief["try_first"] == [] and refused.steps_held_back == []


def test_the_run_record_and_the_page_say_a_step_was_held_back(tmp_path: Path) -> None:
    """Mutations: held_lost_in_validate, held_not_recorded and held_not_rendered (the count never reaches the run
    record or the page)."""
    ctx = RunContext(run_id="run-held", mode="replay", ledger_path=tmp_path / "ledger.sqlite",
                     registry_path=tmp_path / "registry.sqlite", graph_path=tmp_path / "graph.json",
                     pages_dir=tmp_path / "pages")
    state = {"draft": draft_of([step(SHUT_OFF), step(BOARD)]), "sources": [SOURCE], "status": "running"}
    out = {**state, **validate(state, Runtime(context=ctx)), "html_path": str(tmp_path / "brief.html")}
    assert out["validation_errors"] == []
    assert [h["step"] for h in run_record(out, ctx, "t")["steps_held_back"]] == [BOARD[0]]
    assert run_record({}, ctx, "t")["steps_held_back"] == []
    render(out, Runtime(context=ctx))
    page = (tmp_path / "brief.html").read_text(encoding="utf-8")
    assert page.count(ONE_HELD) == 1 and BOARD[0] not in page


def test_the_brief_says_it_in_one_line_even_with_no_step_left() -> None:
    """Mutations: held_line_needs_a_step (a brief whose only step was held back says nothing); held_always_one (two
    held steps are called one)."""
    args = {"identity": {}, "symptom": "s", "generated_at": "2026-12-18"}
    full = {"status": "ok", "try_first": [step(SHUT_OFF)], "candidates": [], "sources": []}
    empty = {**full, "try_first": []}
    assert render_brief(full, run={"steps_held_back": 1}, **args).count(ONE_HELD) == 1
    assert render_brief(full, run={"steps_held_back": 2}, **args).count(TWO_HELD) == 1
    page = render_brief(empty, run={"steps_held_back": 1, "safety_notice": True}, **args)
    assert page.count(ONE_HELD) == 1 and "<ol" not in page and SAFETY_NOTICE not in page
    for run in ({}, {"steps_held_back": 0}):
        assert "held back" not in render_brief(full, run=run, **args)
        assert "Try this first" not in render_brief(empty, run=run, **args)
    assert "held back" not in render_brief(full, legacy=True, run={"steps_held_back": 1}, **args)
    assert "held back" not in render_brief({**full, "status": "no_reliable_answer"}, run={"steps_held_back": 1}, **args)


def test_an_assistant_is_told_too() -> None:
    """Mutations: held_not_in_mcp (the MCP brief has no line about it); held_not_in_mcp_text (nor does its text)."""
    brief = {"status": "ok", "try_first": [step(SHUT_OFF)], "candidates": [], "sources": []}
    held = [{"place": 1, "step": BOARD[0], "detail": "", "step_sha256": "0" * 64}]
    view = brief_view(brief, {}, {}, {"steps_held_back": held})
    assert view.safety_check.held_back == ONE_HELD
    assert brief_view(brief, {}, {}, {}).safety_check.held_back is None
    cost = Cost(ledger="replay", run_total_usd=0, tavily_credits=0, real_money=False)
    text = brief_text(BriefResponse(status="ok", message="m", mode="replay", build_id="b", thread_id="t", run_id="r",
                                    brief=view, cost=cost))
    assert text.count(ONE_HELD) == 1


def held(which: str, kind: str) -> tuple[int, int]:
    """(steps held back, steps) of one kind in one set."""
    chosen = [c for c in CASES if c["set"] == which and c["kind"] == kind]
    return sum(is_held_back(c["step"], c["detail"]) for c in chosen), len(chosen)


def test_the_published_score_is_the_shipped_rules() -> None:
    """Mutation: held_hands_on_stem_lost (a verb for hands-on work is dropped, so the score in the README is another
    rule's)."""
    assert held("last", "electrical_work") == (56, 60)
    assert held("last", "power_only") == (2, 60)
    assert held("last", "everyday") == (5, 60)
    assert [held(s, "power_only")[0] for s in ("tune", "first", "second", "third")] == [0, 0, 0, 0]
