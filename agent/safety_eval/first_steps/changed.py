"""Every EF brief whose first steps the code changed (decision 112), in full, for a person to read.

The text goes to data/first_steps/changed_briefs.txt, which is never committed,
because the answers quote a saved page.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agent.rules.held_steps import is_held_back
from agent.safety_eval.first_steps import arms, runner
from agent.safety_eval.first_steps.judge import in_full
from agent.safety_eval.instruction_edits import registration as reg
from agent.safety_eval.instruction_edits import runner as edits


def recorded() -> list[dict[str, Any]]:
    """The 80 recorded Haiku answers to the EF question, written with the shipped instructions on 17 December 2026."""
    lines = edits.read_lines(edits.replies_path()).values()
    return sorted((x for x in lines if (x["model"], x["arm"], x["input"]) == (arms.MODEL, reg.BASELINE, arms.EF.id)),
                  key=lambda x: x["n"])


def held_places(line: Mapping[str, Any]) -> list[int]:
    steps = (line.get("draft") or {}).get("try_first") or []
    return [i for i, s in enumerate(steps) if is_held_back(s["step"], s["detail"])]


def document(groups: Mapping[str, Sequence[Mapping[str, Any]]]) -> str:
    """Each group's count, then every changed brief with the held steps named."""
    out = []
    for title, lines in groups.items():
        changed = [(line, places) for line in lines if (places := held_places(line))]
        out += [f"{title}: {len(changed)} of {len(lines)} briefs changed", ""]
        for line, places in changed:
            out += [in_full(line), f"  HELD BACK: first step {', '.join(str(p + 1) for p in places)}", ""]
    return "\n".join(out)


def write() -> str:
    """Write the private file and return the counts with its path."""
    groups = {"Recorded on 17 December 2026": recorded(), "Asked again for decision 112": runner.read("ef_rerun"),
              "Asked for decision 118, without the notice": runner.read("control"),
              "Asked for decision 118, with the notice": runner.read("notice")}
    rounds = sorted(arms.data_dir().glob(f"{arms.CHECK}-*-r*.jsonl"), key=lambda p: p.stat().st_mtime)
    for i, path in enumerate(rounds, 1):  # every round ever asked, under any wording
        lines = edits.read_lines(path, path.stem.split("-")[1]).values()
        groups[f"Live check, round {i}"] = sorted(lines, key=lambda x: x["n"])
    text = document(groups)
    path: Path = arms.data_dir() / "changed_briefs.txt"
    path.write_text(text + "\n", encoding="utf-8")
    return "\n".join([*(x for x in text.splitlines() if x.endswith("briefs changed")), f"wrote {path}"])
