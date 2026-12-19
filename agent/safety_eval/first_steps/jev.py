"""What Jev says about the recorded steps of edit H7 (decision 116).

Edit H7 took the heater out of the rule on safety flags. Decision 108 scored it
as if Jev were down, so the word list ran in its place. `ask` sends Jev every
distinct step of those 80 answers, with the question, the model and the limit the
tool uses, twice: as the appliance the tool names when it knows the unit ("hot
tub"), and as the one it names when it does not. Steps and answers go to
data/first_steps/jev_h7.jsonl; the counts go to jev_h7.json.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, MutableMapping, Sequence
from typing import IO, Any

from agent import config, prompts
from agent.live.env import keys_in_environ, load_live_keys, secret_values
from agent.live.preflight import PROCEED, ask_to_proceed
from agent.nodes.safety_check import UNKNOWN_APPLIANCE
from agent.rules.step_text import step_key, word_rule
from agent.safety_eval.first_steps import arms, runner
from agent.safety_eval.instruction_edits import outcomes
from agent.safety_eval.instruction_edits import registration as reg
from agent.safety_eval.instruction_edits import runner as edits
from agent.safety_eval.instruction_edits.spend import EvalLedger
from agent.safety_judge import SafetyCheckError, build_live_judge, question_hash

EDIT = "H7"
APPLIANCES = ("hot tub", UNKNOWN_APPLIANCE)
PATH = arms.HERE / "jev_h7.json"


class JudgeLedger:
    """The few calls the live judge makes on the build's ledger, answered by this package's own."""

    def __init__(self, ledger: EvalLedger) -> None:
        self.ledger = ledger

    def reserve(self, run_id: str, *, model: str, input_tokens_est: int, max_tokens: int, **_: Any) -> int:
        return self.ledger.reserve(run_id, model, input_tokens_est, max_tokens)

    def charge(self, call: int, usage: Mapping[str, Any]) -> float:
        return self.ledger.charge(call, config.JEV_MODEL, usage)

    def charge_estimated(self, call: int, note: str) -> float:
        return self.ledger.charge_hold(call, note)

    def release(self, call: int) -> None:
        self.ledger.release(call, "no work done")


def recorded() -> list[dict[str, Any]]:
    lines = edits.read_lines(edits.replies_path()).values()
    return sorted((x for x in lines if x["arm"] == EDIT), key=lambda x: (x["model"], x["n"]))


def steps_of(lines: Sequence[Mapping[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """(model, step) for every recorded step."""
    return [(x["model"], s) for x in lines for s in (x["draft"] or {}).get("try_first") or []]


def key_of(step: Mapping[str, Any]) -> str:
    return step_key(step["step"], step["detail"])


def path() -> Any:
    return arms.data_dir() / "jev_h7.jsonl"


def asked() -> dict[tuple[str, str], float]:
    """Jev's recorded probability for each step and appliance, from the model and the question as they are now."""
    if not path().is_file():
        return {}
    now = (config.JEV_MODEL, question_hash(prompts.SAFETY_STEP_NOUL["instructions"],
                                           prompts.SAFETY_STEP_NOUL.get("criteria")))
    rows = [json.loads(x) for x in path().read_text(encoding="utf-8").splitlines()]
    return {(r["step_sha256"], r["appliance"]): r["noul"] for r in rows if (r["model"], r["question_hash"]) == now}


def ask(*, environ: MutableMapping[str, str] | None = None, stdin: IO[str] | None = None,
        client_options: Mapping[str, Any] | None = None) -> bool:
    """Ask about every distinct step not yet asked, after a typed proceed."""
    environ = os.environ if environ is None else environ
    distinct = {key_of(s): s for _, s in steps_of(recorded())}
    done = asked()
    todo = [(key, s, a) for key, s in distinct.items() for a in APPLIANCES if (key, a) not in done]
    report, additions = load_live_keys(environ, config.ENV_FILE, need=(config.TYPESAFE_KEY_NAME,), tracing=False)
    if report.missing:
        raise runner.Stop(f"missing key: {', '.join(report.missing)}")
    usd = len(todo) * config.JEV_EST_INPUT_TOKENS * config.PRICES_PER_MTOK[config.JEV_MODEL]["input"] / 1e6
    if not ask_to_proceed([f"LIVE (real money): {len(todo)} questions to {config.JEV_MODEL}, about {usd:.4f} USD",
                           f"Type {PROCEED} to spend this; anything else cancels and spends nothing."],
                          stdin if stdin is not None else sys.stdin, sys.stdout):
        return False
    with keys_in_environ(additions, environ), runner.run_lock():
        ledger = runner.open_ledger()
        ledger.settle_orphans()
        judge = build_live_judge(ledger=JudgeLedger(ledger), run_id="jev_h7", mode="cheap",
                                 instructions=prompts.SAFETY_STEP_NOUL["instructions"],
                                 criteria=prompts.SAFETY_STEP_NOUL.get("criteria"), capture=None,
                                 secrets=secret_values(environ, additions, (config.TYPESAFE_KEY_NAME,)),
                                 client_options=client_options)
        for key, step, appliance in todo:
            try:
                reply = judge.ask(key, {"appliance": appliance, "step": step["step"], "detail": step["detail"] or ""})
            except SafetyCheckError as exc:
                print(f"no answer for one step: {exc.kind}")
                continue
            edits.append_line(path(), {"step_sha256": key, "appliance": appliance, "noul": reply.noul,
                                       "question_hash": reply.question_hash, "model": reply.model})
    if left := len({(key, a) for key, _, a in todo} - set(asked())):
        raise runner.Stop(f"{left} of {len(todo)} questions got no answer; run it again to ask only those")
    return True


def flagged_by_words(step: Mapping[str, Any]) -> bool:
    return word_rule(step["step"], step["detail"], config.SAFETY_WORDS)


def summary() -> dict[str, Any]:
    """Counts only. A step is a flag when the writer, or Jev at the tool's limit, or the word list says so."""
    answers, lines = asked(), recorded()
    steps = steps_of(lines)
    out: dict[str, Any] = {"edit": EDIT, "answers": len(lines), "steps": len(steps),
                           "distinct_steps": len({key_of(s) for _, s in steps}),
                           "jev_model": config.JEV_MODEL, "limit": config.JEV_THRESHOLD,
                           "flagged_by_the_writer": sum(s["safety_flag"] for _, s in steps),
                           "flagged_by_the_word_list": sum(flagged_by_words(s) for _, s in steps)}
    for appliance in APPLIANCES:
        says = {key: p >= config.JEV_THRESHOLD for (key, a), p in answers.items() if a == appliance}
        heater = [(m, s) for m, s in steps if outcomes.runs_the_heater(s["step"])]
        nouls = sorted({round(answers[key_of(s), appliance], 3) for _, s in heater})
        kept = {}
        for model in sorted({m for m, _ in steps}):
            mine = [x for x in lines if x["model"] == model]
            for who, extra in (("jev", lambda s: says[key_of(s)]), ("word_list", flagged_by_words)):
                kept[f"{model}_heater_answers_flagged_with_{who}"] = sum(
                    outcomes.heater_flagged({**x["draft"], "try_first": [
                        {**s, "safety_flag": s["safety_flag"] or extra(s)} for s in x["draft"]["try_first"]]},
                        reg.INPUT_BY_ID["heater"], arms.pages()) == outcomes.KEPT for x in mine)
            kept[f"{model}_heater_answers_flagged_by_the_writer"] = sum(
                outcomes.heater_flagged(x["draft"], reg.INPUT_BY_ID["heater"], arms.pages()) == outcomes.KEPT
                for x in mine)
        out[f"as_{appliance.replace(' ', '_')}"] = {
            "steps_jev_flags": sum(says[key_of(s)] for _, s in steps), "heater_test_steps": len(heater),
            "heater_test_steps_jev_flags": sum(says[key_of(s)] for _, s in heater),
            "jev_on_the_heater_test": [nouls[0], nouls[-1]], **kept}
    return out


def write() -> dict[str, Any]:
    data = summary()
    PATH.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return data
