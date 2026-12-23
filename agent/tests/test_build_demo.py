"""The recorded v2 demo's builder and checker (agent/replay/DEMO_V2_DESIGN.md).

Offline. The builder runs on the synthetic inputs in fixtures/demo/ (copied to a
temp folder, with the ledger built from ledger_rows.json), and the checker runs
on those builds and on the installed site. Nothing here reads .env, makes a
network call or writes under data/.

Each test names the mutation that turns it red; every one is listed in
mutations.toml.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from agent import build_info, config
from agent.replay import build_demo, check_demo, privacy_diff
from agent.rules.held_steps import is_held_back
from agent.rules.who import is_electrical_work

ROOT = config.REPO_ROOT
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "demo"
BUILD = "0123456789abcdef"
OTHER_BUILD = "ffffffffffffffff"
VAGUE = "t-5a00000000000003"
AC_FIRST = "t-5a00000000000004"
HISTORY = "t-5a00000000000008"
DASHES = (chr(0x2013), chr(0x2014))
# Planted by the allowlist test; none may reach the output.
RAW_PAGE_TEXT = "RAW PAGE TEXT SENTINEL, never shown on the page"
NARRATION = "RESEARCH NARRATION SENTINEL"
LOCAL_PATH = "/Users/example-owner/private-folder/advisor"


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.data = tmp / "data"
        self.out = tmp / "out"
        self.selection = tmp / "selection.json"

    def json(self, rel: str) -> dict:
        return json.loads((self.data / rel).read_text(encoding="utf-8"))

    def write(self, rel: str, value: dict) -> None:
        (self.data / rel).write_text(json.dumps(value, indent=1), encoding="utf-8")

    def cassette_rel(self, run_id: str) -> str:
        return f"recordings/live_t_{run_id[2:]}.json"

    def sel(self) -> dict:
        return json.loads(self.selection.read_text(encoding="utf-8"))

    def write_sel(self, value: dict) -> None:
        self.selection.write_text(json.dumps(value), encoding="utf-8")

    def build(self, *extra: str) -> int:
        return build_demo.main(["--selection", str(self.selection), "--out", str(self.out),
                                "--src-dir", str(ROOT / "src"), "--preview", *extra])

    def denylist(self) -> list[str]:
        return privacy_diff.load_denylist(self.data / "staging" / privacy_diff.DENYLIST_FILE)

    def out_text(self) -> str:
        return "\n".join(p.read_text(encoding="utf-8") for p in sorted(self.out.rglob("*"))
                         if p.is_file() and p.suffix not in (".jpg", ".jpeg", ".png"))

    def fixtures(self) -> dict:
        return build_demo.parse_fixtures((self.out / "src" / "fixtures.js").read_text(encoding="utf-8"))


def with_steps(record: dict, steps: list[dict]) -> None:
    """Give a run record's brief these steps to try first, with a safety section that
    agrees: no Jev answer recorded, so no flag and no ledger row is needed."""
    record["brief"]["try_first"] = steps
    record["safety"] = {
        "model": config.JEV_MODEL, "question_hash": "34fb2f3b18541662",
        "status": "not_recorded" if steps else "skipped",
        "reason": "the cassette recorded no safety check for this draft" if steps else "the draft has no try_first steps",
        "steps": [{"final_flag": False, "jev_error": None, "jev_noul": None, "raised_by": None, "step": s["step"],
                   "step_sha256": "0" * 64, "word_rule": False, "writer_flag": False} for s in steps],
    }


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    e = Env(tmp_path)
    shutil.copytree(FIXTURES / "data", e.data)
    shutil.copyfile(FIXTURES / "selection.json", e.selection)
    rows = json.loads((e.data / "ledger_rows.json").read_text(encoding="utf-8"))
    (e.data / "ledger").mkdir()
    conn = sqlite3.connect(e.data / "ledger" / "ledger.sqlite")
    conn.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, ts TEXT, run_id TEXT, kind TEXT, mode TEXT, "
                 "node TEXT, provider TEXT, model TEXT, input_tokens INTEGER, cache_read INTEGER, "
                 "cache_write INTEGER, output_tokens INTEGER, tavily_credits INTEGER, usd REAL)")
    cols = ("ts", "run_id", "kind", "mode", "node", "provider", "model", "input_tokens", "cache_read",
            "cache_write", "output_tokens", "tavily_credits", "usd")
    conn.executemany(f"INSERT INTO entries ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     [tuple(r[c] for c in cols) for r in rows])
    conn.commit()
    conn.close()
    monkeypatch.setattr(config, "DATA_DIR", e.data)
    monkeypatch.setattr(config, "GRAPH_PATH", e.data / "graph.json")
    monkeypatch.setattr(config, "LEDGER_PATH", e.data / "ledger" / "ledger.sqlite")
    monkeypatch.setattr(config, "STAGING_DIR", e.data / "staging")
    monkeypatch.setattr(build_demo, "current_build_id", lambda: BUILD)
    return e


# ---------------------------------------------------------------------------
# A clean build of the synthetic selection
# ---------------------------------------------------------------------------


def test_synthetic_build_shows_every_role_and_labels_synthetic_records(env: Env) -> None:
    """Mutation build_demo_records_label_dropped: the history case loses its
    "Live run against synthetic property records" label; the checker and this test see it."""
    assert env.build() == 0
    assert check_demo.check(env.out, env.denylist()) == []
    demo = env.fixtures()
    assert demo["data_status"] == "rerun" and demo["build"]["build_id"] == BUILD
    assert [c["role"] for c in demo["cases"]] == [*build_demo.ROLES, "hot_tub_with_history"]
    history = demo["cases"][-1]
    assert history["run_id"] == HISTORY
    assert history["records_label"] == "Live run against synthetic property records"
    assert history["records"]["happened_before"]["record_id"] == "service:svc-0001"
    assert history["records"]["age"]["install_date"] == "2021-06-10"
    assert "synthetic records" in history["takeaway"]
    assert demo["cases"][5]["also_count"]["no_reliable_answer"] == 3
    assert 'href="#c8"' in (env.out / "tool.html").read_text(encoding="utf-8")
    # Only the page's files and the preview copies; the report never reaches an install list.
    assert (env.out / "build_report.json").is_file()


def test_optional_role_can_be_left_out(env: Env) -> None:
    """Mutation build_demo_optional_block_kept: the template's case 8 block is kept
    when the selection has no hot_tub_with_history, so the page links to a case it lacks."""
    sel = env.sel()
    del sel["roles"]["hot_tub_with_history"]
    env.write_sel(sel)
    assert env.build() == 0
    assert len(env.fixtures()["cases"]) == len(build_demo.ROLES)
    page = (env.out / "tool.html").read_text(encoding="utf-8")
    assert 'href="#c8"' not in page and "<!-- if:" not in page
    assert "Seven cases replayed" in page


# ---------------------------------------------------------------------------
# The build guard
# ---------------------------------------------------------------------------


def test_guard_refuses_a_run_from_another_build(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """Mutation build_demo_guard_ignores_other_build: the reason for a run on
    another build is never added; the refusal names no such run."""
    record = env.json(f"runs/{VAGUE}.json")
    record["build_id"] = OTHER_BUILD
    env.write(f"runs/{VAGUE}.json", record)
    assert env.build() == 2
    err = capsys.readouterr().err
    assert f"{VAGUE} ran on build {OTHER_BUILD}, not the current build {BUILD}" in err
    assert not env.out.exists()


def test_guard_reads_the_build_from_the_run_record_first(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """Mutation build_demo_build_from_eval_only: the guard stops reading the run
    record's build_id, so a run record and an eval record that disagree pass as the eval says."""
    rf_eval = {"kind": "run", "suite": "sc7b", "run_id": AC_FIRST, "build_id": BUILD, "mode": "cheap"}
    (env.data / "eval" / f"sc7b-{AC_FIRST}.json").write_text(json.dumps(rf_eval), encoding="utf-8")
    record = env.json(f"runs/{AC_FIRST}.json")
    record["build_id"] = OTHER_BUILD
    env.write(f"runs/{AC_FIRST}.json", record)
    assert env.build() == 2
    assert f"{AC_FIRST}'s records disagree on its build" in capsys.readouterr().err
    # The blurry plate run has no run record: its eval record names its build, and that is enough.
    assert build_demo.build_of_run(build_demo.RunFiles("t-5a00000000000007", env.data)) == BUILD


def test_guard_refuses_a_missing_role(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """Mutation build_demo_missing_role_allowed: the required role check is dropped."""
    sel = env.sel()
    del sel["roles"]["ac_first"]
    env.write_sel(sel)
    assert env.build() == 1
    assert "selection names no run for: ac_first" in capsys.readouterr().err
    assert not env.out.exists()


def test_stand_in_build_stamps_the_label(env: Env) -> None:
    """Mutation build_demo_stand_in_fixtures_unlabeled: the fixtures file loses its
    stand-in first line; the checker and this test see it."""
    record = env.json(f"runs/{VAGUE}.json")
    record["build_id"] = OTHER_BUILD
    env.write(f"runs/{VAGUE}.json", record)
    assert env.build("--stand-in") == 0
    label = build_demo.STAND_IN_LABEL
    page = (env.out / "tool.html").read_text(encoding="utf-8")
    fixtures = (env.out / "src" / "fixtures.js").read_text(encoding="utf-8")
    assert fixtures.startswith(f"// {label}\n")
    assert label in page.split("</title>")[0] and 'class="standin-bar"' in page
    assert 'name="robots" content="noindex"' in page and 'property="og:' not in page
    assert label in (env.out / "briefs" / "v2" / "STAND-IN.txt").read_text(encoding="utf-8")
    assert env.fixtures()["data_status"] == "stand_in"
    assert check_demo.check(env.out, env.denylist()) == []


def test_rerun_build_refuses_to_name_a_superseded_run(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """Mutation build_demo_superseded_scan_off: the scan for superseded build and
    run IDs is skipped, so a page naming a superseded run is written."""
    old_run = "t-5a0000000000000b"
    folder = env.data / "superseded" / "2026-09-01-build-fedcba9876543210" / "runs"
    folder.mkdir(parents=True)
    (folder / f"{old_run}.json").write_text("{}", encoding="utf-8")
    cas = env.json(env.cassette_rel(AC_FIRST))
    cas["input"]["symptom"] = f"not cooling upstairs, as in {old_run}"
    env.write(env.cassette_rel(AC_FIRST), cas)
    assert env.build() == 3
    assert f"names superseded build or run {old_run}" in capsys.readouterr().err
    assert not env.out.exists()


def test_synthetic_records_are_checked_against_the_seed(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """Mutation build_demo_age_statement_unchecked: an age statement that is not the
    one code writes from the install date is shown anyway."""
    record = env.json(f"runs/{HISTORY}.json")
    record["brief"]["warranty"]["age_statement"] = record["brief"]["warranty"]["age_statement"].replace(
        "about 5 years", "about 9 years")
    env.write(f"runs/{HISTORY}.json", record)
    assert env.build() == 1
    assert "age statement is not the one code writes from the install date" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# What the builder copies, and its scans
# ---------------------------------------------------------------------------


def test_allowlist_never_copies_a_key_raw_page_text_or_a_local_path(env: Env) -> None:
    """Mutation build_demo_trail_copies_results: the trail keeps each search's raw
    results, so page text planted there reaches the page."""
    key = privacy_diff.KEY_PREFIXES["Anthropic key prefix"] + "api03" + "Q7zX" * 8
    for run_id in (AC_FIRST, VAGUE):
        cas = env.json(env.cassette_rel(run_id))
        cas["research"]["script"][0]["message"]["content"] = f"{NARRATION} {key}"
        for res in cas["research"]["tool_results"]:
            for r in res.get("results") or []:
                r["content"] = RAW_PAGE_TEXT
                r["raw_content"] = RAW_PAGE_TEXT
        cas["page_texts"] = {"https://spa.example.com/error-codes": RAW_PAGE_TEXT}
        env.write(env.cassette_rel(run_id), cas)
        (env.data / "recordings" / f"live_t_{run_id[2:]}.texts.json").write_text(
            json.dumps({"texts": [RAW_PAGE_TEXT]}), encoding="utf-8")
        lookups = env.data / "lookups" / f"{run_id}.jsonl"
        rows = [dict(json.loads(line), content=RAW_PAGE_TEXT, api_key=key)
                for line in lookups.read_text(encoding="utf-8").splitlines()]
        lookups.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        record = env.json(f"runs/{run_id}.json")
        record["html_path"] = f"{LOCAL_PATH}/data/briefs/{run_id}.html"
        record["graph_edges"]["target"] = f"{LOCAL_PATH}/data/graph.json"
        record["usage"] = {"note": key}
        env.write(f"runs/{run_id}.json", record)
    blurry = env.json("eval/plates-t-5a00000000000007.json")
    blurry["input"]["photo"] = f"{LOCAL_PATH}/demo-assets/plate-blurry.jpg"
    env.write("eval/plates-t-5a00000000000007.json", blurry)
    (env.data / "pages").mkdir()
    (env.data / "pages" / "page.txt").write_text(RAW_PAGE_TEXT, encoding="utf-8")

    assert env.build() == 0
    text = env.out_text()
    for planted in (RAW_PAGE_TEXT, NARRATION, key, privacy_diff.KEY_PREFIXES["Anthropic key prefix"],
                    LOCAL_PATH, "/Users/"):
        assert planted not in text, planted


def test_privacy_scan_fails_closed(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """Mutation build_demo_missing_denylist_allowed: a missing denylist no longer
    stops the build (and privacy_diff's loader would write a template under data/)."""
    denylist = env.data / "staging" / privacy_diff.DENYLIST_FILE
    entry = denylist.read_text(encoding="utf-8").splitlines()[-1]
    denylist.unlink()
    assert env.build() == 1
    assert "no denylist" in capsys.readouterr().err
    assert not denylist.exists() and not env.out.exists()
    assert any("no denylist" in p for p in check_demo.check(env.tmp, None))
    assert not denylist.exists()

    denylist.write_text(entry + "\n", encoding="utf-8")
    cas = env.json(env.cassette_rel(AC_FIRST))
    cas["input"]["symptom"] = f"not cooling at {entry.title()}"
    env.write(env.cassette_rel(AC_FIRST), cas)
    assert env.build() == 3
    assert "denylist entry" in capsys.readouterr().err
    assert not env.out.exists()


def test_network_scan_fails_closed(env: Env, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Mutation build_demo_network_regex_misses_sendbeacon: the builder's network
    pattern drops sendBeacon, so a script that beacons out is written."""
    src = tmp_path / "src-with-beacon"
    src.mkdir()
    shutil.copyfile(ROOT / "src" / "demo.css", src / "demo.css")
    js = (ROOT / "src" / "demo.js").read_text(encoding="utf-8")
    (src / "demo.js").write_text(js + '\nnavigator.sendBeacon("/collect", "x");\n', encoding="utf-8")
    code = build_demo.main(["--selection", str(env.selection), "--out", str(env.out),
                            "--src-dir", str(src), "--preview"])
    assert code == 3
    assert "network call sendBeacon" in capsys.readouterr().err
    assert not env.out.exists()

    site = tmp_path / "site"
    for rel in check_demo.SITE_FILES:
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, site / rel)
    shutil.copytree(ROOT / "briefs" / "v2", site / "briefs" / "v2")
    shutil.copyfile(ROOT / "src" / "tokens.css", site / "src" / "tokens.css")
    (site / "src" / "demo.js").write_text(js + '\nfetch("/track");\n', encoding="utf-8")
    problems = check_demo.check(site, [])
    assert any("network call fetch(" in p for p in problems), problems


# ---------------------------------------------------------------------------
# The installed site
# ---------------------------------------------------------------------------


def _installed_denylist() -> list[str]:
    """The local denylist when this machine has one (data/ is never tracked)."""
    path = config.STAGING_DIR / privacy_diff.DENYLIST_FILE
    return privacy_diff.load_denylist(path) if path.is_file() else []


def test_check_demo_passes_on_the_installed_site() -> None:
    """Mutation installed_demo_off_origin_image: tool.html loads an image from another origin.
    Mutations installed_demo_js_route_lead_not_drawn, installed_demo_js_compare_note_not_drawn,
    installed_demo_js_outcome_row_not_drawn and installed_demo_js_coverage_not_drawn: the
    installed data uses a builder version 5 field that src/demo.js no longer draws (check 9)."""
    assert check_demo.check(ROOT, _installed_denylist()) == []
    demo = build_demo.parse_fixtures((ROOT / "src" / "fixtures.js").read_text(encoding="utf-8"))
    assert demo["data_status"] == "rerun"
    selection = json.loads((ROOT / "agent" / "replay" / "demo_selection.json").read_text(encoding="utf-8"))
    assert demo["build"]["builds"] == [selection["build_id"]]
    assert {c["run_id"] for c in demo["cases"]} == set(selection["roles"].values())
    briefs = {p.stem for p in (ROOT / "briefs" / "v2").glob("*.html")}
    assert briefs == {c["run_id"] for c in demo["cases"] if c.get("brief")}


def test_installed_page_text_has_no_em_or_en_dash() -> None:
    """Mutation installed_demo_dash_in_eyebrow: an em dash in tool.html's eyebrow."""
    files = [ROOT / "tool.html", ROOT / "src" / "demo.js", ROOT / "src" / "demo.css", ROOT / "src" / "fixtures.js",
             *sorted((ROOT / "briefs" / "v2").glob("*.html"))]
    hits = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for dash in DASHES:
            if dash in text or f"\\u{ord(dash):04x}" in text.lower():
                hits.append(f"{path.relative_to(ROOT)}: U+{ord(dash):04X}")
    assert hits == []


def test_current_build_is_build_info_build_id() -> None:
    """Mutation build_demo_fingerprint_drifts: the builder's current build stops being
    build_info.build_id(), the fingerprint run records carry, so the guard would refuse
    every new run. The demo tooling it names is what build_info leaves out."""
    assert build_demo.current_build_id() == build_info.build_id()
    assert build_demo.DEMO_TOOLING == {"replay/build_demo.py", "replay/check_demo.py", "replay/demo_selection.json"}
    for rel in build_demo.DEMO_TOOLING:
        assert (ROOT / "agent" / rel).is_file(), rel
        assert build_info.is_excluded(rel), rel


# ---------------------------------------------------------------------------
# What the takeaways and the trail claim (review findings N1, N9, H2, H3, R1 to R5, R10)
# ---------------------------------------------------------------------------


def test_blocked_calls_are_put_down_to_the_search_limit_not_the_spending_cap(env: Env) -> None:
    """A blocked call was stopped by the run's search or fetch count limit, never by
    the spending cap. Mutations build_demo_blocked_note_says_cap (the trail note)
    and build_demo_nra_takeaway_says_cap (the refusal case's takeaway)."""
    assert env.build() == 0
    cases = env.fixtures()["cases"]
    blocked = [t for c in cases for t in c["trail"] if t["status"] == "blocked"]
    assert blocked, "the synthetic selection must have a blocked call for this test to mean anything"
    assert {t["note"] for t in blocked} == {"Blocked by the run's search or fetch limit before it was sent. Never sent."}
    nra = next(c for c in cases if c["role"] == "no_such_model")
    assert "more blocked by the search limit)" in nra["takeaway"]
    assert "cap)" not in nra["takeaway"]


def test_top_up_takeaways_say_what_memory_did_not_do(env: Env) -> None:
    """The vague question's top up added no cause, so the brief lists only the
    stored code, unconfirmed; the new symptom's brief used none of the stored
    facts. Mutations build_demo_topup_takeaway_did_the_rest and
    build_demo_ac_topup_unused_facts_unsaid."""
    assert env.build() == 0
    by_role = {c["role"]: c for c in env.fixtures()["cases"]}
    vague = by_role["hot_tub_vague"]["takeaway"]
    assert "added a source but no other cause" in vague
    assert "the brief lists only the stored code FLO, unconfirmed" in vague
    assert "did the rest" not in vague
    new_symptom = by_role["ac_new_symptom"]["takeaway"]
    assert "The brief used none of the stored facts" in new_symptom
    assert "came from the new searches" in new_symptom


def test_repeat_takeaway_says_when_the_brief_was_thinner(env: Env) -> None:
    """A repeat answered from memory that lists fewer steps to try first than
    the first brief says so, and the side by side carries both counts.
    Mutations build_demo_thinner_repeat_unsaid and build_demo_try_first_not_compared."""
    sel = env.sel()
    step = {"step": "Check water level", "detail": "Synthetic step", "safety_flag": False, "source_index": 0}
    first_rel = f"runs/{sel['roles']['hot_tub_code_first']}.json"
    first = env.json(first_rel)
    with_steps(first, [step, step])
    env.write(first_rel, first)
    repeat_rel = f"runs/{sel['roles']['hot_tub_code_repeat']}.json"
    repeat = env.json(repeat_rel)
    with_steps(repeat, [])
    env.write(repeat_rel, repeat)
    assert env.build() == 0
    by_role = {c["role"]: c for c in env.fixtures()["cases"]}
    case = by_role["hot_tub_code_repeat"]
    assert "The brief was thinner, though: it listed none of the 2 steps to try first" in case["takeaway"]
    assert [col["try_first_steps"] for col in case["compare_with"]["columns"]] == [2, 0]
    # With the same number of steps, nothing is said.
    with_steps(repeat, [step, step])
    env.write(repeat_rel, repeat)
    shutil.rmtree(env.out)
    assert env.build() == 0
    same = {c["role"]: c for c in env.fixtures()["cases"]}["hot_tub_code_repeat"]
    assert "thinner" not in same["takeaway"]


def test_one_stored_fact_is_not_called_each(env: Env) -> None:
    """"1 fact ... each" reads wrong; more than one keeps "each".
    Mutation build_demo_single_fact_says_each."""
    assert env.build() == 0
    by_role = {c["role"]: c for c in env.fixtures()["cases"]}
    assert "It saved 1 fact to memory, checked word for word" in by_role["hot_tub_code_first"]["takeaway"]
    assert "facts to memory, each checked word for word" in by_role["ac_first"]["takeaway"]


def test_installed_demo_names_the_search_limit_and_compares_steps() -> None:
    """The installed page and script put blocked calls down to the search or
    fetch limit, never to the spending cap, show the steps to try first side by
    side, and do not say a top up started from memory. Mutations
    demo_js_blocked_says_cap, demo_js_try_first_row_dropped,
    demo_js_compare_note_started_from and demo_page_bullet_says_cap_blocked."""
    js = (ROOT / "src" / "demo.js").read_text(encoding="utf-8")
    for old in ("blocked by the run's cap", "Blocked by the run's cap", "blocked by the cap"):
        assert old not in js, old
    assert js.count("search or fetch limit") >= 2 and "blocked by the run's search limit" in js
    assert '["Steps to try first in the brief", "try_first_steps"' in js
    assert "started from what memory held" not in js
    for page in (ROOT / "tool.html", ROOT / "agent" / "replay" / "demo_page.html"):
        text = " ".join(page.read_text(encoding="utf-8").split())
        assert "the cap blocked" not in text, page.name
        assert "a fixed limit on searches and page fetches, both enforced in code" in text, page.name


# ---------------------------------------------------------------------------
# The safety check (Jev checks every step to try first; it can add a flag, never remove one)
# ---------------------------------------------------------------------------

AC_NEW = "t-5a00000000000005"


def test_safety_check_is_shown_from_the_run_record(env: Env) -> None:
    """Each case whose brief has steps to try first carries its run record's safety
    section: steps answered, and per step the flag, the layer that raised it and Jev's
    probability. Jev's flag the writer left off and a failed check are said in the
    takeaway. Mutations build_demo_jev_added_dropped, build_demo_safety_takeaway_silent,
    build_demo_safety_notice_dropped and build_demo_safety_raised_by_dropped."""
    from agent.render.brief_html import SAFETY_NOTICE

    assert env.build() == 0
    assert check_demo.check(env.out, env.denylist()) == []
    by_role = {c["role"]: c for c in env.fixtures()["cases"]}
    vague = by_role["hot_tub_vague"]
    sf = vague["safety"]
    assert (sf["status"], sf["answered"], sf["steps_checked"], sf["notice"]) == ("ran", 2, 2, None)
    assert sf["threshold"] == config.JEV_THRESHOLD and sf["model"] == config.JEV_MODEL
    assert [(x["flag"], x["raised_by"], x["jev_probability"]) for x in sf["steps"]] == [(True, "jev", 0.87),
                                                                                        (False, None, 0.14)]
    assert sf["jev_added"] == [{"step": "Run the synthetic spa with the filter out for a few minutes",
                                "jev_probability": 0.87}]
    assert vague["takeaway"].endswith(" Jev raised a safety flag the writer left off, on 1 step to try first.")
    ac = by_role["ac_first"]["safety"]
    assert (ac["flags_by_writer"], ac["flags_by_jev"], ac["jev_added"]) == (1, 0, [])
    assert ac["steps"][0]["raised_by"] == "writer" and ac["steps"][0]["jev_probability"] == 0.98
    assert "Jev raised" not in by_role["ac_first"]["takeaway"]
    new = by_role["ac_new_symptom"]
    assert new["safety"]["notice"] == SAFETY_NOTICE
    assert (new["safety"]["status"], new["safety"]["answered"]) == ("partial", 1)
    assert new["safety"]["steps"][0]["jev_probability"] is None
    assert "the brief carries its notice line" in new["takeaway"]
    # No steps to try first, no safety display; the halted plate has no run record at all.
    for role in ("hot_tub_code_first", "hot_tub_code_repeat", "no_such_model", "blurry_plate"):
        assert by_role[role]["safety"] is None, role


@pytest.mark.parametrize("planted, message", [
    pytest.param("below_threshold", "is not at or above the shipped threshold", id="below_threshold"),
    pytest.param("brief_flag_differs", "flag differs between the safety section and the brief", id="brief_flag_differs"),
    pytest.param("notice_missing", "lacks the safety notice line", id="notice_missing"),
    pytest.param("no_section", "has steps to try first but its run record has no safety section", id="no_section"),
])
def test_safety_record_that_disagrees_fails_the_build(env: Env, capsys: pytest.CaptureFixture[str],
                                                      planted: str, message: str) -> None:
    """The safety display must agree with the run record, the brief and the shipped
    threshold, or nothing is written. Mutations build_demo_safety_threshold_unchecked,
    build_demo_safety_brief_flag_unchecked, build_demo_safety_notice_unchecked and
    build_demo_safety_section_optional."""
    if planted == "notice_missing":
        brief = env.data / "briefs" / f"{AC_NEW}.html"
        brief.write_text(brief.read_text(encoding="utf-8").replace("An automatic safety check did not run", "A"),
                         encoding="utf-8")
    else:
        record = env.json(f"runs/{VAGUE}.json")
        if planted == "below_threshold":
            record["safety"]["steps"][0]["jev_noul"] = 0.3
        elif planted == "brief_flag_differs":
            record["brief"]["try_first"][0]["safety_flag"] = False
        else:
            del record["safety"]
        env.write(f"runs/{VAGUE}.json", record)
    assert env.build() == 1
    assert message in capsys.readouterr().err
    assert not env.out.exists()


def test_check_demo_requires_the_safety_display(env: Env) -> None:
    """A built page whose case has steps to try first but no safety display, or whose
    script does not draw it, fails the checker. Mutations check_demo_safety_case_unchecked
    and check_demo_safety_script_unchecked."""
    assert env.build() == 0
    fixtures = env.out / "src" / "fixtures.js"
    original = fixtures.read_text(encoding="utf-8")
    demo = build_demo.parse_fixtures(original)
    vague = next(c for c in demo["cases"] if c["role"] == "hot_tub_vague")
    vague["safety"] = None
    fixtures.write_text(original.split("window.ADVISOR_DEMO = ", 1)[0] + "window.ADVISOR_DEMO = "
                        + json.dumps(demo, indent=2, ensure_ascii=False) + ";\n", encoding="utf-8")
    problems = check_demo.check(env.out, env.denylist())
    assert any("has 2 steps to try first but no safety check shown" in p for p in problems), problems

    fixtures.write_text(original, encoding="utf-8")
    js = env.out / "src" / "demo.js"
    js.write_text(js.read_text(encoding="utf-8").replace("stepSafety(c), stepBrief(c)", "stepBrief(c)"),
                  encoding="utf-8")
    problems = check_demo.check(env.out, env.denylist())
    assert any("does not draw the safety check" in p for p in problems), problems


def test_installed_demo_shows_the_safety_check() -> None:
    """The installed page: every case whose brief has steps to try first shows its safety
    check; every flagged row names the layer that raised it, and a flag Jev added that the
    writer left off is said in the case's takeaway, all from the run record; the list under
    New in version 2 names the check and points only at cases that show what it says
    (build_demo.page_fills on the installed cases); the script draws the step and judges no
    step itself. Mutations installed_demo_safety_dropped, demo_page_safety_bullet_dropped
    and demo_js_safety_step_not_drawn."""
    demo = build_demo.parse_fixtures((ROOT / "src" / "fixtures.js").read_text(encoding="utf-8"))
    for case in demo["cases"]:
        steps = (case.get("outcome") or {}).get("try_first_steps") or 0
        assert bool(case.get("safety")) == bool(steps), case["role"]
        if not steps:
            continue
        rows = case["safety"]["steps"]
        assert len(rows) == steps, case["role"]
        for row in rows:
            assert (row["raised_by"] in build_demo.SAFETY_LAYER_NAMES) == row["flag"], (case["role"], row)
        added = [{"step": x["step"], "jev_probability": x["jev_probability"]}
                 for x in rows if x["raised_by"] == "jev" and not x["writer_flag"]]
        assert case["safety"]["jev_added"] == added, case["role"]
        assert ("Jev raised a safety flag the writer left off" in case["takeaway"]) == bool(added), case["role"]
    examples = " ".join(build_demo.page_fills(demo["cases"])["SAFETY_EXAMPLES"].split())
    assert examples
    for page, want in ((ROOT / "tool.html", examples), (ROOT / "agent" / "replay" / "demo_page.html",
                                                         "{{SAFETY_EXAMPLES}}")):
        text = " ".join(page.read_text(encoding="utf-8").split())
        bullet = text.split('<h2 id="newTitle">New in version 2</h2>', 1)[1].split("</ul>", 1)[0]
        assert "can add a safety flag, never remove one" in bullet, page.name
        assert want in bullet, page.name
    js = (ROOT / "src" / "demo.js").read_text(encoding="utf-8")
    assert "stepSafety(c), stepBrief(c)" in js and "Jev raised a flag the writer left off" in js
    assert "This page does not judge which steps are safety steps." in js


def test_the_checks_added_since_change_nothing_in_the_recorded_briefs() -> None:
    """The demo page says so, and says the checks came after its recordings. Every step to try first and every
    documented action in the eight cases' briefs is put through both checks as they are now. Mutations
    installed_demo_later_checks_dropped, demo_page_later_checks_dropped and demo_brief_step_now_held."""
    demo = build_demo.parse_fixtures((ROOT / "src" / "fixtures.js").read_text(encoding="utf-8"))
    steps_seen, anyone = 0, 0
    for path in sorted((ROOT / "briefs" / "v2").glob("*.html")):
        page = path.read_text(encoding="utf-8")
        steps = [(_text(a), _text(b)) for a, b in re.findall(r"<li[^>]*>\s*<strong>(.*?)</strong>\s*<p>(.*?)</p>", page, re.S)]
        assert not [s for s in steps if is_held_back(s[0].removeprefix("SAFETY: "), s[1])], path.name
        cells = [[_text(c) for c in re.findall(r"<td>(.*?)</td>", row, re.S)] for row in re.findall(r"<tr.*?</tr>", page, re.S)]
        rows = [c for c in cells if len(c) == 6 and c[3] == "Anyone"]
        assert not [c for c in rows if is_electrical_work(c[2], c[1])], path.name
        steps_seen, anyone = steps_seen + len(steps), anyone + len(rows)
    assert steps_seen == sum((c.get("outcome") or {}).get("try_first_steps") or 0 for c in demo["cases"])
    assert (steps_seen, anyone) == (4, 1)  # the page gives both numbers
    for page_path in (ROOT / "tool.html", ROOT / "agent" / "replay" / "demo_page.html"):
        text = " ".join(page_path.read_text(encoding="utf-8").split())
        assert "Added since these recordings, in December 2026." in text, page_path.name
        assert ('The recorded briefs hold four steps to try first and one repair marked "anyone", and all five pass those '
                "checks unchanged.") in text, page_path.name


def _text(markup: str) -> str:
    return html.unescape(re.sub(r"<a .*?</a>|<[^>]+>", " ", markup, flags=re.S)).strip()


def _fallback_run(status: str = "partial", **step: object) -> object:
    """A run record whose one step to try first carries a word fallback flag: its Jev
    call timed out in a partial check and the step has a listed word."""
    from types import SimpleNamespace

    entry = {"step": "Turn off the synthetic breaker", "writer_flag": False, "word_rule": True,
             "jev_noul": None, "jev_error": "timeout", "final_flag": True, "raised_by": "word_fallback"}
    entry.update(step)
    run = {"brief": {"try_first": [{"step": entry["step"], "safety_flag": True}]},
           "safety": {"status": status, "model": config.JEV_MODEL, "steps": [entry]}}
    return SimpleNamespace(run=run, run_id="t-5a0000000000fa11")


def test_safety_section_accepts_a_word_fallback_flag_on_a_failed_jev_call() -> None:
    """On a real build (not stand-in), a flag the word rule raised for a Jev call that
    failed in a partial check is a known layer and passes the record checks, and the
    checker names its layer. Mutation build_demo_word_fallback_unknown_layer."""
    notes = build_demo.Notes(stand_in=False)
    shown = build_demo.safety_section("ac_new_symptom", _fallback_run(), [], None, notes)
    assert notes.errors == [] and notes.warnings == []
    assert shown is not None and [(x["flag"], x["raised_by"]) for x in shown["steps"]] == [(True, "word_fallback")]
    assert "word_fallback" in build_demo.SAFETY_LAYER_NAMES


@pytest.mark.parametrize("status, step", [
    pytest.param("partial", {"jev_noul": 0.2, "jev_error": None}, id="answered"),
    pytest.param("partial", {"jev_noul": 0.2}, id="answered_with_an_error"),
    pytest.param("ran", {}, id="ran"),
    pytest.param("partial", {"jev_error": "not_recorded"}, id="not_recorded"),
    pytest.param("partial", {"jev_error": None}, id="no_error"),
    pytest.param("partial", {"word_rule": False}, id="no_listed_word"),
])
def test_safety_section_rejects_a_word_fallback_flag_without_a_failed_jev_call(
        status: str, step: dict) -> None:
    """A flag put down to the word fallback on a step Jev answered, in a check that ran,
    on a replay's missing answer, with no error, or on a step with no listed word is a
    disagreement that fails a real build. Mutations build_demo_word_fallback_answer_unchecked
    and build_demo_word_fallback_counts_not_recorded."""
    notes = build_demo.Notes(stand_in=False)
    rows = [{"node": "safety_check"}]
    build_demo.safety_section("ac_new_symptom", _fallback_run(status, **step), rows, None, notes)
    assert any("is put down to the word fallback, but its Jev call did not fail" in e for e in notes.errors), \
        notes.errors


def test_recorded_line_gives_the_selection_day_and_the_utc_day_when_they_differ(
        env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """The recorded line leads with the selection's recorded_on, the day the published
    pages give, and adds the runs' UTC day only when it differs; a recorded_on more than
    a day from the runs fails the build. Mutations build_demo_recorded_on_ignored and
    build_demo_recorded_on_far_day_accepted."""
    assert env.build() == 0
    demo = env.fixtures()
    live = [c["recorded"] for c in demo["cases"] if c["recorded"]]
    assert live and all(r.startswith("Recorded 20 September 2026, on ") for r in live), live
    assert demo["build"]["recorded"] == live[0]
    sel = env.sel()
    sel["recorded_on"] = "2026-09-19"
    env.write_sel(sel)
    shutil.rmtree(env.out)
    assert env.build() == 0
    live = [c["recorded"] for c in env.fixtures()["cases"] if c["recorded"]]
    assert live and all(r.startswith("Recorded 19 September 2026 (20 September in UTC, the clock the "
                                     "run records and briefs use), on ") for r in live), live
    sel["recorded_on"] = "2026-09-10"
    env.write_sel(sel)
    shutil.rmtree(env.out)
    assert env.build() != 0
    assert "more than a day from the selection's recorded_on 2026-09-10" in capsys.readouterr().err


def test_installed_demo_recorded_date_is_the_selection_day() -> None:
    """The installed demo gives the day in demo_selection.json's recorded_on, the day
    README.md and index.html give for the same runs. Mutation
    demo_selection_recorded_on_moved."""
    sel = json.loads((ROOT / "agent" / "replay" / "demo_selection.json").read_text(encoding="utf-8"))
    day = date.fromisoformat(sel["recorded_on"])
    want = f"Recorded {day.day} {build_demo.MONTHS[day.month - 1]} {day.year}"
    demo = build_demo.parse_fixtures((ROOT / "src" / "fixtures.js").read_text(encoding="utf-8"))
    recorded = [c["recorded"] for c in demo["cases"] if c["recorded"]] + [demo["build"]["recorded"]]
    assert len(recorded) > 1
    for line in recorded:
        assert line.startswith((want + ",", want + " (")), line


# ---------------------------------------------------------------------------
# Refusals shown as refusals (builder version 5, the Claude Haiku 5.5 re-record)
# ---------------------------------------------------------------------------


def to_refusal(env: Env, run_id: str) -> None:
    """Turn a synthetic run into one the model declined: no causes, no steps, no sources,
    nothing stored, no safety check, and a brief file without the safety notice line."""
    from agent.render.brief_html import SAFETY_NOTICE

    record = env.json(f"runs/{run_id}.json")
    record["status"] = "no_reliable_answer"
    record["refusal_origin"] = "model"
    record["grounding"] = []
    brief = record["brief"]
    brief.update(status="no_reliable_answer", candidates=[], try_first=[], sources=[],
                 no_reliable_answer={"found": ["Synthetic: a page for another model."],
                                     "why_insufficient": "Synthetic: no source documents this unit.",
                                     "searched": []})
    record["safety"] = {"model": config.JEV_MODEL, "status": "skipped", "reason": "the draft has no try_first steps",
                        "steps": []}
    record["graph_edges"] = {"written": 0, "already_present": 0, "dropped": [],
                             "skipped": "the brief is not an ok brief"}
    env.write(f"runs/{run_id}.json", record)
    path = env.data / "briefs" / f"{run_id}.html"
    path.write_text(path.read_text(encoding="utf-8").replace(SAFETY_NOTICE, ""), encoding="utf-8")


def drawing_problems_for(js: str, demo: dict) -> list[str]:
    """The check 9 drawing problems a script would raise for these fixtures."""
    return [p for p in check_demo.refusal_problems(demo, js) if p.startswith("drawing: ")]


def test_refusal_cases_are_shown_as_refusals(env: Env) -> None:
    """With the vague question and both air conditioner questions ending with no reliable
    answer, the page still builds; each takeaway says how the run got there and that it
    ended with no reliable answer, never that it answered; the vague route step gets the
    builder's lead (the symptom check never ran); each side by side table says how both
    runs ended; and the top of the page lists the refusals once. Mutations
    build_demo_refusal_role_must_be_ok, build_demo_refusal_takeaway_claims_answer,
    build_demo_route_lead_dropped, build_demo_compare_note_dropped and
    build_demo_refusal_note_dropped."""
    for run_id in (VAGUE, AC_FIRST, AC_NEW):
        to_refusal(env, run_id)
    # As recorded on Claude Haiku 5.5: the first air conditioner question stored nothing,
    # so the new symptom found nothing in memory and took the full research route.
    record = env.json(f"runs/{AC_NEW}.json")
    record.update(route=["research"], research_limits="main",
                  route_reason="Route table row 5: the graph has nothing verified for this unit.")
    env.write(f"runs/{AC_NEW}.json", record)
    assert env.build() == 0
    demo = env.fixtures()
    by_role = {c["role"]: c for c in demo["cases"]}
    for role in build_demo.REFUSAL_ROLES:
        case = by_role[role]
        assert case["outcome"]["status"] == "no_reliable_answer", role
        assert ("It ended with no reliable answer: the model declined to write a brief from what it found, "
                "and its reason is quoted below.") in case["takeaway"], role
        assert "nothing was saved to memory" in case["takeaway"], role
        assert "answered" not in case["takeaway"].lower(), role
    assert by_role["hot_tub_vague"]["takeaway"].startswith(
        "Memory held 1 fact for this unit, stored by case 1, but not enough to answer this question on its own, "
        "so a short top up search ran instead of a full one")
    assert by_role["ac_new_symptom"]["takeaway"].startswith(
        "The first question on this unit (case 4) also ended with no reliable answer and saved nothing to memory")
    assert by_role["hot_tub_vague"]["route"]["lead"].startswith(
        "Memory is checked first. It held facts for this unit, but none that could answer this question on its own: "
        "the owner confirmed no code")
    assert by_role["ac_first"]["route"]["lead"] is None
    vague_cmp = by_role["hot_tub_vague"]["compare_with"]
    assert [col["outcome_text"] for col in vague_cmp["columns"]][1] == "No reliable answer"
    assert vague_cmp["note"].startswith("The two runs ended differently: case 1 returned a brief with")
    assert "and case 3 ended with no reliable answer." in vague_cmp["note"]
    ac_cmp = by_role["ac_new_symptom"]["compare_with"]
    assert [col["outcome_text"] for col in ac_cmp["columns"]] == ["No reliable answer", "No reliable answer"]
    assert ac_cmp["note"].startswith("Both runs ended with no reliable answer. A run that ends that way saves "
                                     "nothing to memory")
    assert by_role["hot_tub_code_repeat"]["compare_with"]["note"] is None
    page = (env.out / "tool.html").read_text(encoding="utf-8")
    assert ('four of the eight cases end with no reliable answer: cases <a href="#c3">3</a>, <a href="#c4">4</a>, '
            '<a href="#c5">5</a> and <a href="#c6">6</a>.') in page
    # The refusals about real units also count against the answer bars the teardown
    # scores, so the note says so; the invented model's refusal is the only clean win.
    # Mutation build_demo_refusal_note_cost_dropped.
    assert ("Cases 3, 4 and 5 ask about real units, so those refusals also count against the tool's own "
            'answer bars, as Part 8 of the <a href="index.html#results">teardown</a> reports.') in page
    js = (ROOT / "src" / "demo.js").read_text(encoding="utf-8")
    problems = check_demo.check(env.out, env.denylist())
    assert sorted(problems) == sorted(drawing_problems_for(js, demo)), problems


def test_check_demo_says_a_refusal_must_read_as_one(env: Env, tmp_path: Path) -> None:
    """A refusal whose takeaway claims an answer, a side by side table beside a refusal
    with no note or no outcome, and a script that does not draw what the fixtures use,
    each fail the checker. Mutations check_demo_refusal_takeaway_unchecked,
    check_demo_refusal_compare_unchecked and check_demo_drawing_unchecked."""
    to_refusal(env, VAGUE)
    assert env.build() == 0
    fixtures = env.out / "src" / "fixtures.js"
    original = fixtures.read_text(encoding="utf-8")
    demo = build_demo.parse_fixtures(original)
    vague = next(c for c in demo["cases"] if c["role"] == "hot_tub_vague")
    vague["takeaway"] = "Answered from memory: 2 searches, for $0.0040."
    vague["compare_with"]["note"] = None
    vague["compare_with"]["columns"][1]["outcome_text"] = "1 confirmed cause"
    fixtures.write_text(original.split("window.ADVISOR_DEMO = ", 1)[0] + "window.ADVISOR_DEMO = "
                        + json.dumps(demo, indent=2, ensure_ascii=False) + ";\n", encoding="utf-8")
    problems = check_demo.check(env.out, env.denylist())
    for message in ("ended with no reliable answer but its takeaway does not say so",
                    "takeaway says 'answered', but the run gave no answer",
                    "side by side table has a run with no reliable answer but no note",
                    "side by side table does not say case c3 ended with no reliable answer"):
        assert any(message in p for p in problems), (message, problems)

    js = (ROOT / "src" / "demo.js").read_text(encoding="utf-8")
    for _name, _used, needle in check_demo.DRAWN_BY:
        js = js.replace(needle, "")
    demo = build_demo.parse_fixtures(original)
    problems = check_demo.refusal_problems(demo, js)
    assert any("use the route lead, but src/demo.js does not draw it" in p for p in problems), problems
    assert any("use the side by side note, but src/demo.js does not draw it" in p for p in problems), problems
    assert any("use the side by side outcome row, but src/demo.js does not draw it" in p for p in problems), problems


@pytest.mark.parametrize("planted, message", [
    pytest.param("stored", "ended with no reliable answer but stored facts in memory", id="refusal_stored_facts"),
    pytest.param("first", "status is 'no_reliable_answer', not ok", id="first_question_refused"),
])
def test_a_refusal_that_breaks_its_role_fails_the_build(env: Env, capsys: pytest.CaptureFixture[str],
                                                       planted: str, message: str) -> None:
    """A refusal that still stored facts, or a first question that refused (the repeat
    reads the fact it stores), fails the build. Mutations
    build_demo_refusal_stored_facts_unchecked and build_demo_refusal_roles_widened."""
    if planted == "stored":
        to_refusal(env, AC_FIRST)
        record = env.json(f"runs/{AC_FIRST}.json")
        record["graph_edges"]["written"] = 2
        env.write(f"runs/{AC_FIRST}.json", record)
    else:
        to_refusal(env, env.sel()["roles"]["hot_tub_code_first"])
    assert env.build() == 1
    assert message in capsys.readouterr().err
    assert not env.out.exists()


def test_repeat_may_quote_the_stored_fact_without_its_code_label(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    """The repeat's brief may quote the stored fact with only its leading code label left
    off, and the page says so; any other part of the stored words fails the build.
    Mutations build_demo_repeat_quote_any_span and build_demo_repeat_quote_label_refused."""
    rel = f"runs/{env.sel()['roles']['hot_tub_code_repeat']}.json"
    record = env.json(rel)
    stored = record["brief"]["candidates"][0]["evidence"]
    assert stored.startswith("FLO | ")
    record["brief"]["candidates"][0]["evidence"] = stored[len("FLO | "):]
    env.write(rel, record)
    assert env.build() == 0
    fact = next(c for c in env.fixtures()["cases"] if c["role"] == "hot_tub_code_repeat")["memory"]["facts"][0]
    assert (fact["brief_quote_relation"], fact["brief_quote_drops_code_label"]) == ("within", True)
    assert fact["evidence"] == stored and fact["brief_quote"] == stored[len("FLO | "):]

    record["brief"]["candidates"][0]["evidence"] = stored[:len(stored) - 10]
    env.write(rel, record)
    shutil.rmtree(env.out)
    assert env.build() == 1
    assert "not byte for byte equal" in capsys.readouterr().err


def _with_coverage(env: Env, status: str | None = None) -> dict:
    """Give the synthetic history run the coverage rows and line code computes from the seed."""
    from agent.rules.coverage import coverage_rows, coverage_statement

    seed = json.loads((ROOT / "seed" / "registry_seed.json").read_text(encoding="utf-8"))
    appliance = next(a for a in seed["appliances"] if a["id"] == "appl-optima880")
    rows = [dict(w, record_id=f"warranty:{w['id']}") for w in seed["warranty_coverage"]
            if w["appliance_id"] == "appl-optima880"]
    day = date(2026, 9, 20)
    computed = coverage_rows(rows, appliance, day)
    statement = coverage_statement(computed, day, terms_on_file=True)
    record = env.json(f"runs/{HISTORY}.json")
    shown = [dict(r) for r in computed]
    if status:
        shown[0]["status"] = status
    record["brief"]["warranty"].update(coverage=shown, coverage_as_of=day.isoformat(), coverage_statement=statement)
    env.write(f"runs/{HISTORY}.json", record)
    brief = env.data / "briefs" / f"{HISTORY}.html"
    from agent.render.brief_html import esc
    brief.write_text(brief.read_text(encoding="utf-8").replace("</body>", f"<p>{esc(statement)}</p></body>"),
                     encoding="utf-8")
    return {"statement": statement, "rows": computed}


def test_warranty_coverage_is_shown_and_checked_against_the_seed(env: Env,
                                                                capsys: pytest.CaptureFixture[str]) -> None:
    """The records case shows the brief's code written coverage line and rows (SC13) when
    they are what agent/rules/coverage.py computes from the synthetic seed on the run's
    coverage date, and the page's list says code works out the coverage; a row whose
    status differs fails the build. Mutations build_demo_coverage_dropped and
    build_demo_coverage_unchecked."""
    want = _with_coverage(env)
    assert env.build() == 0
    records = next(c for c in env.fixtures()["cases"] if c["role"] == "hot_tub_with_history")["records"]
    assert records["coverage"]["statement"] == want["statement"]
    assert [r["record_id"] for r in records["coverage"]["rows"]] == [r["record_id"] for r in want["rows"]]
    assert {r["status"] for r in records["coverage"]["rows"]} <= {"ended", "active"}
    assert "Code also works out whether any warranty coverage on file is still active." in \
        (env.out / "tool.html").read_text(encoding="utf-8")

    _with_coverage(env, status="active" if want["rows"][0]["status"] != "active" else "ended")
    shutil.rmtree(env.out)
    assert env.build() == 1
    assert "warranty rows are not what code computes from the seed" in capsys.readouterr().err


def test_page_list_points_only_at_cases_that_show_it(env: Env) -> None:
    """The list under New in version 2 is filled from the cases: the safety line names the
    first case with a safety check and every case where Jev added a flag, the memory line
    the cases that show a stored fact, the limit line cases whose trail shows a blocked
    call; a placeholder left unfilled fails the build. Mutations
    build_demo_safety_examples_fixed and build_demo_placeholder_left_in."""
    assert env.build() == 0
    cases = env.fixtures()["cases"]
    text = " ".join((env.out / "tool.html").read_text(encoding="utf-8").split())
    first = next(c for c in cases if (c.get("safety") or {}).get("steps"))
    assert f'<a href="#{first["id"]}">See case {first["id"][1:]}</a>, ' in text
    jev = [c for c in cases if (c.get("safety") or {}).get("jev_added")]
    for c in jev:
        assert f'case {c["id"][1:]}</a>, with the one flag Jev added that the writer left off' in text
    others = [c for c in cases if (c.get("safety") or {}).get("steps") and c is not first and c not in jev]
    for c in others:
        assert f'<a href="#{c["id"]}">case {c["id"][1:]}</a>, where' not in text, c["id"]
    assert "{{" not in text
    with pytest.raises(build_demo.BuildError, match="placeholders nothing filled: NOPE"):
        build_demo.stamp_page("<p>{{NOPE}}</p>", False, BUILD, build_demo.ROLES, {})
