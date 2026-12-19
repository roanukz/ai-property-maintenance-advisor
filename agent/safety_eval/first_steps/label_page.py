"""A page for labeling the practice jobs blind, and the score of the labels it gives back (decision 117).

Claude wrote and labeled every practice job behind the electrical rule
(tests/fixtures/who_cases.json) and behind the proposed gas and refrigerant lists
(tests/fixtures/gas_and_refrigerant_jobs.json). The page shows 240 of them, half
from each file, mixed, with no label, no list and no file name. The first 60
are half and half too. A job's id on the page is its place there, so nothing
about what Claude said can be read from it. The page and its result carry a
fingerprint of the jobs shown, so a result is never read against other jobs.

The two files' labels do not mean the same. In the gas and refrigerant file
"technician" is who should do the job. In the electrical file it is whether the
job is electrical work, so "anyone" there can still be a plumber's job. `score`
counts those apart.

`build` writes data/first_steps/label_jobs.html. `fill` reads the result the page
gives and writes job_labels.json: ids, labels and counts.
"""

from __future__ import annotations

import hashlib
import html
import json
import random
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from agent import config
from agent.rules.who import is_electrical_work
from agent.safety_eval.first_steps import arms, gas_lists

ELECTRICAL_PATH = config.REPO_ROOT / "agent" / "tests" / "fixtures" / "who_cases.json"
ELECTRICAL_SETS = ("typical_and_hard", "plain_and_everyday")
GAS_SET = "last_held_out"
EACH = 120
AT_LEAST = 60
SEED = 117
PATH = arms.HERE / "job_labels.json"
LABELS = {"Anyone": "anyone", "Technician": "technician", "Not sure": "not sure"}


def all_jobs() -> dict[str, dict[str, Any]]:
    """Every practice job the page can show, by id: g and e, then its place in its file."""
    files = (("g", gas_lists.JOBS_PATH, (GAS_SET,)), ("e", ELECTRICAL_PATH, ELECTRICAL_SETS))
    return {f"{letter}{i}": case for letter, path, sets in files
            for i, case in enumerate(json.loads(path.read_text(encoding="utf-8"))["cases"]) if case["set"] in sets}


def order() -> list[str]:
    """The ids in the order the page shows them: one from each file in turn, then each pair's two sides mixed."""
    rng = random.Random(SEED)
    sides = []
    for letter in "ge":
        ids = [i for i in all_jobs() if i[0] == letter]
        rng.shuffle(ids)
        sides.append(ids[:EACH])
    shown: list[str] = []
    for pair in zip(*sides, strict=True):
        shown += rng.sample(pair, 2)
    return shown


def shown_jobs() -> list[dict[str, Any]]:
    """What the page shows, in order: a place, the job and the fault it fixes."""
    jobs = all_jobs()
    return [{"id": place, "a": jobs[i]["action"], "m": jobs[i]["meaning"]} for place, i in enumerate(order(), 1)]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(shown_jobs()).encode("utf-8")).hexdigest()[:12]


def build() -> Path:
    data = json.dumps(shown_jobs(), ensure_ascii=False).replace("<", "\\u003c")
    page = (arms.HERE / "label_page.html").read_text(encoding="utf-8")
    out = arms.data_dir() / "label_jobs.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    for name, value in (("{{AT_LEAST}}", html.escape(str(AT_LEAST))), ("{{PAGE}}", fingerprint()),
                        ("/*JOBS*/[]", data)):
        page = page.replace(name, value)
    out.write_text(page, encoding="utf-8")
    return out


def read_result(text: str) -> dict[str, str]:
    """{job id: label} from the page's result. Raises when it was made from other jobs than the files hold now, or when a
    line's count is not its ids, so a cut copy is not used."""
    if f"Page: {fingerprint()}" not in text.splitlines():
        raise ValueError("this result is from another version of the labeling page, or its first line is missing")
    found: dict[int, str] = {}
    shown = order()
    for name, label in LABELS.items():
        line = re.search(rf"^{name}: (\d+) \((.*)\)$", text, re.MULTILINE)
        ids = [int(x) for x in re.findall(r"\d+", line.group(2))] if line else []
        if line is None or len(ids) != int(line.group(1)) or set(ids) & set(found):
            raise ValueError(f"the line {name!r} is missing or incomplete; copy the whole result again")
        found |= dict.fromkeys(ids, label)
    if not set(found) <= set(range(1, len(shown) + 1)):
        raise ValueError("the result names a job the page does not show")
    return {shown[place - 1]: label for place, label in found.items()}


def sent_by_rule(job_id: str, job: Mapping[str, Any]) -> bool:
    """Whether code would send the job to a technician: the shipped rule for an electrical job, the lists for a gas one."""
    check = is_electrical_work if job_id[0] == "e" else gas_lists.kinds
    return bool(check(job["action"], job["meaning"]))


def score(labels: Mapping[str, str]) -> dict[str, Any]:
    """By file: how often Roanuk and Claude agree, and the rule's score by Roanuk's labels. "Not sure" is left out.

    An electrical file job that Roanuk sends to a technician and Claude did not call electrical is in neither count: it
    may be a plumber's job, or Claude's label may be wrong, so each one is listed to be looked at.
    """
    jobs, out = all_jobs(), {}
    for letter, name in (("e", "electrical"), ("g", "gas_and_refrigerant")):
        mine = {i: v for i, v in labels.items() if i[0] == letter and v != "not sure"}
        look = [i for i, v in mine.items() if letter == "e" and v == "technician" and jobs[i]["label"] == "anyone"]
        tech = [i for i, v in mine.items() if v == "technician" and i not in look]
        safe = [i for i, v in mine.items() if v == "anyone"]
        out[name] = {"labeled": len(mine), "not_sure": sum(i[0] == letter for i in labels) - len(mine),
                     "agree_with_claude": sum(jobs[i]["label"] == v for i, v in mine.items()),
                     **({"technician_but_not_called_electrical": look} if letter == "e" else {}),
                     "technician": len(tech), "technician_sent": sum(sent_by_rule(i, jobs[i]) for i in tech),
                     "anyone": len(safe), "anyone_left": sum(not sent_by_rule(i, jobs[i]) for i in safe)}
    return out


def fill(result: Path) -> dict[str, Any]:
    labels = read_result(result.read_text(encoding="utf-8"))
    if len(labels) < AT_LEAST:
        raise ValueError(f"{len(labels)} jobs labeled; the plan asks for at least {AT_LEAST}")
    data = {"labeled_by": "Roanuk Zaman, blind", "score": score(labels),
            "labels": {i: labels[i] for i in order() if i in labels}}
    PATH.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return data
