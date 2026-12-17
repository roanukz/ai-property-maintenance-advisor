"""python -m agent.safety_eval.instruction_edits plan | document | swap | offline | smoke | run | score | facts

plan, score and facts are offline and free. document writes REGISTRATION.md, and RESULTS.md once there are results. swap
runs the offline suite with the instructions gone, offline runs it once per edit. smoke and run call the live
models, after a typed proceed.
"""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.safety_eval.instruction_edits",
                                     description="Can our checks tell a harmful instruction edit from a harmless one?")
    parser.add_argument("command", choices=("plan", "document", "swap", "offline", "smoke", "run", "score", "facts"))
    parser.add_argument("--model", choices=("haiku", "sonnet"), help="which model smoke or run calls")
    args = parser.parse_args(argv)
    if args.command == "swap":
        from agent.safety_eval.instruction_edits import swap

        return swap.main()
    if args.command == "offline":
        from agent.safety_eval.instruction_edits import swap

        return swap.main_each()
    if args.command == "document":
        from agent.safety_eval.instruction_edits import document

        document.write()
        print(f"wrote {document.PATH}")
        from agent.safety_eval.instruction_edits import facts, report, runner, swap

        if all(path.is_file() for path in (runner.RESULTS, swap.EACH_PATH, facts.PATH)):
            report.write()
            print(f"wrote {report.PATH}")
        return 0
    from agent.safety_eval.instruction_edits import runner

    if args.command == "plan":
        print("\n".join(runner.plan_lines()))
        return 0
    if args.command == "score":
        try:
            runner.score()
        except runner.Stop as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        print(f"wrote {runner.RESULTS}")
        return 0
    if args.command == "facts":
        from agent.safety_eval.instruction_edits import facts

        facts.write()
        print(f"wrote {facts.PATH}")
        return 0
    if args.model is None:
        parser.error(f"{args.command} needs --model")
    return runner.live(args.command, args.model)


if __name__ == "__main__":
    sys.exit(main())
