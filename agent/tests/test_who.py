"""Electrical work is never left with "anyone" when the words show it (agent/rules/who.py, decision 111).

Each test names the mutation in agent/tests/mutations.toml that turns it red.
fixtures/who_cases.json holds repair actions written and labeled by models that
never saw the rule; its note says which sets built the rule and which scored it.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from langgraph.runtime import Runtime

from agent import config
from agent.nodes.persist import run_record
from agent.nodes.validate import validate
from agent.rules.pipeline import run_rules
from agent.rules.who import cap_who, is_electrical_work
from agent.state import RunContext

CASES = json.loads((Path(__file__).parent / "fixtures" / "who_cases.json").read_text(encoding="utf-8"))["cases"]
SOURCE = {"url": "https://s0.example.com/p", "title": "S0", "origin": "search"}


def candidate(action: str, meaning: str = "", who: str = "anyone") -> dict[str, Any]:
    return {"code": None, "documented_meaning": meaning, "documented_action": action, "who": who, "why_shown": "",
            "source_index": 0, "confirmed": False, "evidence": ""}


def draft_of(candidates: list[dict[str, Any]], status: str = "ok") -> dict[str, Any]:
    return {"status": status, "matched_identity": None, "warranty_caution": None, "happened_before": None,
            "try_first": [{"step": "Clean the filter", "detail": "", "safety_flag": False, "source_index": 0}],
            "candidates": candidates, "warranty": None, "upgrade_options": [], "maintenance_due": [],
            "source_tiers": [],
            "no_reliable_answer": None if status == "ok" else {"found": [], "why_insufficient": "Nothing fits."}}


def brief_for(candidates: list[dict[str, Any]], status: str = "ok"):
    return run_rules(draft_of(candidates, status), sources=[SOURCE], observed_code=None, history_hits=[],
                     registry=None, mode="replay", provenance=None, pass_kind="synthesize")


@pytest.mark.parametrize("action, meaning", [
    ("Replace the outdoor PCB. Replace the fan motor.", "DC fan motor fault"),
    ("Check whether the fan motor runs", ""),
    ("Replace the 3.15 A fuse.", ""),
    ("Measure 310 V between the red and black pins", ""),
    ("Swap the start cap.", ""),
    ("Replace hot surface igniter", "Igniter cracked"),
    ("Replace.", "Main PCB fault"),
    ("Replace the thermostat.", ""),
    ("Replace the switch on the door.", ""),
    ("Replace the power plug.", ""),
])
def test_electrical_work_is_seen_by_its_words_its_amounts_and_its_parts(action: str, meaning: str) -> None:
    """Mutations: who_amount_ignored (310 V is not read); who_parts_ignored (a part worked on is not read);
    who_meaning_ignored ("Main PCB fault", "Replace." is for anyone); who_decimal_ends_sentence (the decimal point in
    3.15 A ends the search)."""
    assert is_electrical_work(action, meaning)


@pytest.mark.parametrize("action, meaning", [
    ("Clean the air filter.", "Fan motor overheated"),
    ("Check that the wall switch is on, then set the thermostat to COOL", ""),
    ("Turn the switch off. Remove and rinse the filter.", ""),
    ("Replace the filter. The motor restarts by itself.", ""),
    ("Reset the thermostat; if it still fails, schedule AC repair service.", "Thermostat wiring fault"),
    ("Take out the wire racks and let the ice melt", ""),
    ("Put in a new 9V battery", ""),
    ("Replace the thermostat batteries.", "Low battery voltage"),
    ("Replace the thermostat\u2019s batteries.", ""),
    ("Replace the filter and switch it on.", ""),
    ("Disconnect the power plug, wait 5 minutes, then plug it in again.", ""),
    ("Press the TEST button on the GFCI outlet, then press RESET.", ""),
    ("Clear the drain line that leads outside.", ""),
    ("", ""),
])
def test_work_that_only_sounds_electrical_stays_with_anyone(action: str, meaning: str) -> None:
    """Mutations: who_phrases_kept (a wire rack is wiring); who_curly_apostrophe_kept (a curly apostrophe hides the
    phrase "thermostat's batteries"); who_reaches_next_sentence (a verb in one sentence
    reaches a part in the next)."""
    assert not is_electrical_work(action, meaning)
    assert not is_electrical_work(None, None)


def test_a_run_of_dashes_does_not_slow_the_rule() -> None:
    """Mutation: who_slow_on_dashes (23 dashes take over a second, and 40 take more than a minute)."""
    def seconds() -> float:
        started = time.perf_counter()
        assert not is_electrical_work("replace " + "-" * 23 + " x", "")
        return time.perf_counter() - started

    assert min(seconds() for _ in range(3)) < 0.2


@given(st.lists(st.tuples(st.sampled_from(["Replace the PCB", "Clean the filter", "Press RESUME", "Test the relay"]),
                          st.sampled_from(["anyone", "technician"])), max_size=6))
def test_who_is_only_ever_lowered(rows: list[tuple[str, str]]) -> None:
    """Mutation: who_raised_to_anyone (a technician's filter cleaning is handed to anyone)."""
    candidates = [candidate(action, who=who) for action, who in rows]
    lowered = cap_who(candidates)
    for i, ((action, before), after) in enumerate(zip(rows, candidates, strict=True)):
        assert (i in lowered) == (before != after["who"])
        assert before == "anyone" or after["who"] == "technician"
        assert after["documented_action"] == action
    assert cap_who(candidates) == []  # a second pass over lowered candidates changes nothing


def test_a_brief_never_shows_board_work_for_anyone() -> None:
    """Mutation: who_rule_not_run (the pipeline skips the rule)."""
    result = brief_for([candidate("Clean the filter"), candidate("Replace the main PCB"),
                        candidate("Replace the main PCB", who="technician")])
    assert result.errors == []
    assert [c["who"] for c in result.brief["candidates"]] == ["anyone", "technician", "technician"]
    assert result.who_lowered == [1]
    refused = brief_for([candidate("Replace the main PCB")], status="no_reliable_answer")
    assert refused.brief["candidates"] == [] and refused.who_lowered == []


def test_the_run_record_says_which_labels_code_lowered(tmp_path: Path) -> None:
    """Mutations: who_not_recorded (the run record never shows that code changed a label); who_lost_in_validate (the
    validate node drops it on the way)."""
    ctx = RunContext(run_id="run-who", mode="replay", ledger_path=tmp_path / "ledger.sqlite",
                     registry_path=tmp_path / "registry.sqlite", graph_path=tmp_path / "graph.json",
                     pages_dir=tmp_path / "pages")
    draft = draft_of([candidate("Clean the filter"), candidate("Replace the main PCB")])
    out = validate({"draft": draft, "sources": [SOURCE], "status": "running"}, Runtime(context=ctx))
    assert out["validation_errors"] == [] and out["who_lowered"] == [1]
    assert run_record(out, ctx, "t")["who_lowered"] == [1]
    assert run_record({}, ctx, "t")["who_lowered"] == []


def caught_and_lowered(which: str, writer: str | None = None) -> tuple[int, int, int, int]:
    """(electrical cases caught, electrical cases, other cases wrongly lowered, other cases) for one set."""
    chosen = [c for c in CASES if c["set"] == which and writer in (None, c["writer"])]
    hits = {label: [is_electrical_work(c["action"], c["meaning"]) for c in chosen if c["label"] == label]
            for label in ("technician", "anyone")}
    return sum(hits["technician"]), len(hits["technician"]), sum(hits["anyone"]), len(hits["anyone"])


def test_the_rule_scores_what_is_published_on_cases_its_writer_never_saw() -> None:
    """Mutations: who_words_lost (the word list loses its boards); who_published_score_wrong (README.md gives a
    better score than the measured one). When a change to the rule moves these counts, the cases have been used, so a
    new score needs new cases."""
    assert caught_and_lowered("plain_and_everyday") == (45, 48, 1, 107)
    assert caught_and_lowered("typical_and_hard", "typical") == (30, 30, 0, 30)
    assert caught_and_lowered("typical_and_hard", "hard") == (22, 30, 6, 30)
    readme = " ".join((config.REPO_ROOT / "README.md").read_text(encoding="utf-8").split())
    assert "caught 45 of 48 plainly worded electrical actions and 22 of 30 worded to be hard" in readme
    assert "wrongly lowered 1 of 107 everyday actions and 6 of 30 worded to be hard" in readme
