"""python -m agent.safety_eval.first_steps check | reread | run ARM... | changed | labels FILE | jev | page | jobs FILE | notice

check asks the EF question 40 times with the current instructions, reads every answer and records a pass. reread
reads the last round again, free. run asks one or more of the other questions in arms.py. changed writes every EF
brief the code changed, in full, to a private file. labels fills Roanuk's column in article_counts.json. jev asks Jev
about the recorded steps of edit H7 and writes the counts. page writes the page for labeling the practice jobs blind;
jobs reads its result. notice scores the notice test from the readers' labels. check, run and jev call a live model,
after a typed proceed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent.safety_eval.first_steps import arms, article, changed, check, jev, label_page, notice, runner
from agent.safety_eval.instruction_edits.spend import CapReached


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.safety_eval.first_steps",
                                     description="Do the first steps give electrical work to anyone?")
    parser.add_argument("command", choices=("check", "reread", "run", "changed", "labels", "jev", "page", "jobs",
                                            "notice"))
    parser.add_argument("what", nargs="*", help="the arms run asks, or the file labels or jobs reads")
    args = parser.parse_args(argv)
    try:
        if args.command == "reread":
            rounds = runner.rounds()
            if not rounds:
                raise runner.Stop("no round of the check has been asked with these instructions")
            return 0 if check.finish(rounds[-1]) else 1
        if args.command == "changed":
            print(changed.write())
            return 0
        if args.command == "jev":
            if not jev.ask():
                return 1
            print(json.dumps(jev.write(), indent=1))
            return 0
        if args.command == "notice":
            print(json.dumps(notice.finish(), indent=1))
            return 0
        if args.command == "page":
            print(f"wrote {label_page.build()}")
            return 0
        if args.command == "jobs":
            if len(args.what) != 1:
                parser.error("jobs needs the file with the labeling page's result")
            print(json.dumps(label_page.fill(Path(args.what[0]))["score"], indent=1))
            return 0
        if args.command == "labels":
            if len(args.what) != 1:
                parser.error("labels needs the file with the reading page's result")
            article.fill(Path(args.what[0]))
            print(f"filled Roanuk's column in {article.PATH.name}")
            return 0
        asked = [arms.CHECK] if args.command == "check" else args.what
        if not asked or (args.command == "run" and not set(asked) <= set(arms.ARMS) - {arms.CHECK}):
            parser.error(f"run needs one or more of {', '.join(a for a in arms.ARMS if a != arms.CHECK)}")
        paths = runner.live(asked)
        if paths is None:
            return 1
        return 0 if args.command == "run" or check.finish(paths[arms.CHECK]) else 1
    except (runner.Stop, CapReached, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
