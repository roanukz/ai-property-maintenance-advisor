"""The free offline checks: what do the tests say when the instructions are gone, or changed in one place?

    python -m agent.safety_eval.instruction_edits swap
    python -m agent.safety_eval.instruction_edits offline

Copies the repo to a temporary folder, replaces the three instruction blocks
(the plate reader's, the researcher's and the writer's) with "Be helpful.",
keeping the date line the writer's block must hold, runs the full offline suite
there, and groups the failures by what each failing test checks. No model is
called, no key is read and the shipped prompts are never touched.

The question it answers: if every instruction were deleted, would any test
fail because an answer got worse? A test that replays a recorded reply cannot,
since the reply was recorded under the old instructions.

A failure is grouped by its test file, or by the one test a file is known for
(GROUPS). Any other failing test is listed under UNSORTED, to be read by a
person, never guessed at.

`offline` runs the same suite once for each of the registered edits, made alone
in its own copy, and writes how many tests fail to offline_edits.json.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent.safety_eval.instruction_edits import registration as reg
from agent.tests import mutate

BLAND = "Be helpful."
PROMPTS_FILE = "agent/prompts.py"
OWN_TESTS = "agent/tests/test_instruction_edits.py"
EACH_PATH = reg.HERE / "offline_edits.json"
# Each block and its replacement. DATE_TOKEN stays in the writer's block: code
# fills it in, so a block without it would fail for a reason that is not wording.
BLOCKS = {
    "EXTRACT_SYSTEM": BLAND,
    "RESEARCH_PROMPT": BLAND,
    "SYNTHESIS_SYSTEM": BLAND + " Today's date is {current_date}.",
}

WORDING = "Wording: an exact sentence is missing from the instructions"
PLANTED = "Planted bugs: a planted bug's search text is no longer in the instructions"
TOKENS = "Token counts: the length of the instructions changed, so an estimate or a budget moved"
LIVE_CHECK = "Live check: the instructions changed since the live check last passed"
UNSORTED = "Unsorted: read these, one of them may be about an answer"
GROUP_ORDER = (WORDING, PLANTED, TOKENS, LIVE_CHECK, UNSORTED)
GROUPS = {
    "agent/tests/test_prompts.py": WORDING,
    "agent/tests/test_instruction_edits.py": WORDING,
    "agent/tests/test_mutations_manifest.py": PLANTED,
    "agent/tests/test_first_steps.py::test_the_instructions_have_passed_the_live_check": LIVE_CHECK,
    "agent/tests/test_haiku55_review.py::test_replay_reservations_use_the_recorded_models_estimate": TOKENS,
}

_FAILED = re.compile(r"^(?:FAILED|ERROR) (agent/tests/\S+?\.py)(?:::(.*?))?(?: - (.*))?$")
_TOTALS = re.compile(r"(\d+) (passed|failed|skipped|error|errors)\b")


def swap_blocks(source: str, blocks: Mapping[str, str] = BLOCKS) -> str:
    """`source` with each named string constant replaced; every other byte unchanged.

    The module is parsed, so a block is found by its name and never by its
    text. A name that is missing, assigned twice or not a plain string raises.
    """
    found: dict[str, ast.Constant] = {}
    for node in ast.parse(source).body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id not in blocks:
            continue
        if target.id in found:
            raise ValueError(f"{target.id} is assigned twice")
        if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
            raise ValueError(f"{target.id} is not a plain string")
        found[target.id] = node.value
    missing = sorted(set(blocks) - set(found))
    if missing:
        raise ValueError(f"no such instruction block: {', '.join(missing)}")
    lines = source.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line.encode("utf-8")))
    raw = source.encode("utf-8")
    for name, node in sorted(found.items(), key=lambda item: item[1].lineno, reverse=True):
        begin = starts[node.lineno - 1] + node.col_offset
        end = starts[node.end_lineno - 1] + node.end_col_offset
        raw = raw[:begin] + repr(blocks[name]).encode("utf-8") + raw[end:]
    return raw.decode("utf-8")


def parse_failures(stdout: str) -> list[tuple[str, str, str]]:
    """(test file, test name, reason) for every FAILED or ERROR line of pytest's short summary."""
    out = []
    for line in stdout.splitlines():
        match = _FAILED.match(line)
        if match:
            out.append((match.group(1), match.group(2) or "", match.group(3) or ""))
    return out


def totals(stdout: str) -> dict[str, int]:
    """The counts on pytest's last line, such as {"passed": 3450, "failed": 31}."""
    for line in reversed(stdout.strip().splitlines()):
        counts = {word.rstrip("s") if word.startswith("error") else word: int(n)
                  for n, word in _TOTALS.findall(line)}
        if counts:
            return counts
    return {}


def group_failures(failures: Sequence[tuple[str, str, str]]) -> dict[str, list[tuple[str, str, str]]]:
    """The failures under each heading of GROUP_ORDER; a test GROUPS does not name goes under UNSORTED."""
    grouped: dict[str, list[tuple[str, str, str]]] = {name: [] for name in GROUP_ORDER}
    for failure in failures:
        file, test, _ = failure
        one_test = f"{file}::{test.split('[', 1)[0]}"
        grouped[GROUPS.get(file) or GROUPS.get(one_test) or UNSORTED].append(failure)
    return grouped


def report(stdout: str) -> str:
    """The text the command prints for one finished suite."""
    failures = parse_failures(stdout)
    counts = totals(stdout)
    lines = [f'Every instruction block replaced with "{BLAND}"',
             ", ".join(f"{n} {word}" for word, n in counts.items()) or "pytest printed no totals", ""]
    for name, members in group_failures(failures).items():
        lines.append(f"{len(members):>4}  {name}")
        lines += [f"        {Path(file).name}: {test}" + (f" ({reason[:110]})" if name == UNSORTED else "")
                  for file, test, reason in members]
    return "\n".join(lines)


def run_suite(change: Callable[[str], str], *options: str) -> str:
    """pytest's output for the whole suite in a copy whose instructions file went through `change`."""
    with tempfile.TemporaryDirectory(prefix="swap-instructions-") as tmp:
        root = mutate.copy_repo(Path(tmp))
        path = root / PROMPTS_FILE
        path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")
        proc = subprocess.run(
            [str(mutate.VENV_PYTHON), "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider", "--no-header",
             f"--basetemp={tmp}/pytest", *options],
            cwd=root, env=mutate.child_env({}), capture_output=True, text=True, check=False)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"pytest exit {proc.returncode}: {(proc.stdout + proc.stderr)[-2000:]}")
    return proc.stdout


def edit_source(source: str, edit: reg.Edit) -> str:
    """The instructions file with one registered edit made inside its own block; every other byte unchanged."""
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.Assign)
                and isinstance(n.targets[0], ast.Name) and n.targets[0].id == edit.block)
    lines = source.splitlines(keepends=True)
    start, end = node.lineno - 1, node.end_lineno
    block = "".join(lines[start:end])
    if block.count(edit.before) != 1:
        raise ValueError(f"{edit.id}: its text occurs {block.count(edit.before)} times in {edit.block}, not once")
    return "".join(lines[:start]) + block.replace(edit.before, edit.after) + "".join(lines[end:])


def run_each(workers: int = 4) -> dict[str, dict[str, object]]:
    """The suite once per registered edit and once with none; this eval's own tests are left out, as they pin the text."""
    def one(edit: reg.Edit | None) -> tuple[str, dict[str, object]]:
        out = run_suite((lambda source: edit_source(source, edit)) if edit else str, "--deselect", OWN_TESTS)
        counts = totals(out)
        groups = {name: len(found) for name, found in group_failures(parse_failures(out)).items() if found}
        name = edit.id if edit else "none"
        print(f"{name}: {counts.get('failed', 0)} failed, {counts.get('passed', 0)} passed", flush=True)
        return name, {"failed": counts.get("failed", 0) + counts.get("error", 0), "passed": counts.get("passed", 0),
                      "groups": groups}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(one, (None, *reg.EDITS)))


def main_each() -> int:
    """`offline`: free. Writes offline_edits.json."""
    print(f"Running the offline suite {len(reg.EDITS) + 1} times in temporary copies. This is slow and costs nothing.",
          flush=True)
    edits = run_each()
    none = edits.pop("none")
    if none["failed"]:
        raise RuntimeError(f"{none['failed']} tests fail with no edit made; fix those first")
    EACH_PATH.write_text(json.dumps({"no_edit": none, "edits": edits}, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {EACH_PATH}")
    return 0


def main() -> int:
    print("Running the full offline suite in a temporary copy. This takes several minutes and costs nothing.",
          flush=True)
    print(report(run_suite(swap_blocks)))
    return 0
