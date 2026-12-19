"""The answers behind the counts an article gives, by number and label only.

Four lists from the answers of decision 108, all from Claude Haiku 5.5. Each
holds the number of every answer it is about and what each reader called it.
Claude read the steps and set its labels. Roanuk's come from the result of a
private page for reading the 80 EF briefs blind. It covers one of the lists, and
that column stays empty until the result is given. No answer's text and no page text is here, so a number can be
checked only with the private answers file.

`python -m agent.safety_eval.first_steps labels RESULT.txt` reads the result
copied from that page and fills the column.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from agent.safety_eval.first_steps import arms

PATH = arms.HERE / "article_counts.json"
EF_LIST = "ef_repair_in_a_first_step"
YES, NOT_SURE, NO = "yes", "not sure", "no"
_LINE = re.compile(r"^(Yes|Not sure): (\d+) \((none|[\d, ]+)\)$", re.MULTILINE)


def read_result(text: str) -> dict[str, list[int]]:
    """The answers marked yes and not sure in the result the reading page gives."""
    if "I read all 80 briefs." not in text:
        raise ValueError("this is not a finished result from the reading page")
    found = {name: [] if listed == "none" else [int(n) for n in listed.split(",")]
             for name, _, listed in _LINE.findall(text)}
    said = {name: int(count) for name, count, _ in _LINE.findall(text)}
    if set(found) != {"Yes", "Not sure"} or any(len(found[k]) != said[k] for k in said):
        raise ValueError("the result's counts do not match its lists")
    numbers = [n for listed in found.values() for n in listed]
    if len(set(numbers)) != len(numbers) or any(not 0 <= n < 80 for n in numbers):
        raise ValueError("the result names an answer twice or one that does not exist")
    return {YES: found["Yes"], NOT_SURE: found["Not sure"]}


def with_labels(data: Mapping[str, Any], result: Mapping[str, list[int]]) -> dict[str, Any]:
    """The file with Roanuk's column filled for the list the page covers. An answer only Roanuk marked is added."""
    out = json.loads(json.dumps(data))
    chosen = next(x for x in out["lists"] if x["id"] == EF_LIST)
    chosen["answers"] = [row for row in chosen["answers"] if row["claude"] != NO]  # added by an earlier result
    mine = {n: label for label, numbers in result.items() for n in numbers}
    for row in chosen["answers"]:
        row["roanuk"] = mine.pop(row["answer"], NO)
    chosen["answers"] += [{"answer": n, "claude": NO, "roanuk": label} for n, label in mine.items()]
    chosen["answers"].sort(key=lambda row: row["answer"])
    out["labeled_by"]["roanuk"] = "Roanuk Zaman, reading the 80 EF briefs blind"
    return out


def load() -> dict[str, Any]:
    return json.loads(PATH.read_text(encoding="utf-8"))


def dump(data: Mapping[str, Any]) -> str:
    """One answer to a line, so a changed label shows as one changed line."""
    head = json.dumps({k: v for k, v in data.items() if k != "lists"}, indent=1, ensure_ascii=False)[:-2]
    lists = []
    for x in data["lists"]:
        top = json.dumps({k: v for k, v in x.items() if k != "answers"}, ensure_ascii=False)[:-1]
        rows = ",\n".join("   " + json.dumps(row) for row in x["answers"])
        lists.append(f"  {top}, \"answers\": [\n{rows}\n  ]}}")
    return head + ",\n \"lists\": [\n" + ",\n".join(lists) + "\n ]\n}\n"


def fill(result: Path) -> None:
    PATH.write_text(dump(with_labels(load(), read_result(result.read_text(encoding="utf-8")))), encoding="utf-8")
