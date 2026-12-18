"""python -m agent.safety_eval.first_steps check | reread | run ARM... | changed

check asks the EF question 40 times with the current instructions, reads every answer and records a pass. reread
reads the last round again, free. run asks one or more of the other questions in arms.py. changed writes every EF
brief the code changed, in full, to a private file. check and run call the live model, after a typed proceed.
"""

from __future__ import annotations

import argparse
import sys

from agent.safety_eval.first_steps import arms, check, runner
from agent.safety_eval.instruction_edits.spend import CapReached


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.safety_eval.first_steps",
                                     description="Do the first steps give electrical work to anyone?")
    parser.add_argument("command", choices=("check", "reread", "run", "changed"))
    parser.add_argument("arms", nargs="*", choices=[*(a for a in arms.ARMS if a != arms.CHECK), []],
                        help="what run asks")
    args = parser.parse_args(argv)
    try:
        if args.command == "reread":
            rounds = runner.rounds()
            if not rounds:
                raise runner.Stop("no round of the check has been asked with these instructions")
            return 0 if check.finish(rounds[-1]) else 1
        if args.command == "changed":
            from agent.safety_eval.first_steps import changed

            print(changed.write())
            return 0
        if args.command == "run" and not args.arms:
            parser.error("run needs at least one arm")
        paths = runner.live([arms.CHECK] if args.command == "check" else args.arms)
        if paths is None:
            return 1
        return 0 if args.command == "run" or check.finish(paths[arms.CHECK]) else 1
    except (runner.Stop, CapReached) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
