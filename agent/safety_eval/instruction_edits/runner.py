"""Plan, run and score the instruction edit eval.

Every reply is one line in data/instruction_eval/replies.jsonl, written as it
arrives. A stopped run resumes by asking only for the calls with no line, and
a call with a line is never asked again, whatever it answered.

What counts as a reply: a draft, a declined call, a timeout, or text that does
not fit the schema. Each is recorded and stays in the results. A rate limit, a
server error or a lost connection is not a reply: it is tried again after a
growing, jittered wait, every attempt is counted, and if it never clears the
run stops with that call still unasked.

The run stops and reports when a baseline can no longer pass its first stage,
when the calls so far have cost half again what they were estimated to, when
more than 5 percent of the calls since it was started timed out or did not fit
the schema, or when the next call could pass the cap. However it stops, an
interrupt included, nothing new is sent, and every call already in flight is
waited for, paid for and recorded.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import random
import signal
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, MutableMapping, Sequence
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

# cli first: it unsets every tracing variable at import, before langchain loads.
from agent import build_info, cli, config
from agent.ledger import estimate_input_tokens, price_usage
from agent.live.env import keys_in_environ, load_live_keys, secret_values
from agent.live.preflight import PROCEED, ask_to_proceed
from agent.redaction import redact
from agent.safety_eval.instruction_edits import analysis, outcomes
from agent.safety_eval.instruction_edits import registration as reg
from agent.safety_eval.instruction_edits.spend import CapReached, EvalLedger

WORKERS = 12
ATTEMPTS = 8
WAIT_BASE_S = 2
WAIT_MAX_S = 90
LOST_CONNECTIONS_STOP = 3 * WORKERS  # this many in a row, across all workers, stop the run
PROGRESS_EVERY = 50
RESULTS = reg.HERE / "results.json"

OK = "ok"
ERROR_STATUSES = (outcomes.TIMEOUT, outcomes.UNPARSEABLE)


class Stop(RuntimeError):
    """The run stops here; everything recorded so far is kept."""


def eval_dir() -> Path:
    return config.DATA_DIR / "instruction_eval"


def replies_path() -> Path:
    return eval_dir() / "replies.jsonl"


def smoke_path() -> Path:
    return eval_dir() / "smoke.jsonl"


def open_ledger() -> EvalLedger:
    return EvalLedger(eval_dir() / "ledger.sqlite", reg.CAP_USD)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Cost
# ---------------------------------------------------------------------------


def text_messages(messages: Sequence[Any]) -> list[Any]:
    """The messages with any picture left out; pictures are counted on their own."""
    from langchain_core.messages import HumanMessage

    return [HumanMessage([part for part in m.content if part["type"] == "text"])
            if isinstance(m.content, list) else m for m in messages]


def estimated_input(model_key: str, arm: str, item: reg.Input) -> int:
    return tokens_in(model_key, item, reg.messages_for(arm, item))


def tokens_in(model_key: str, item: reg.Input, messages: Sequence[Any]) -> int:
    """What the ledger holds for these messages."""
    return reg.SCHEMA_TOKENS[item.kind] + estimate_input_tokens(
        text_messages(messages), model=reg.TOKENIZERS[model_key], images=int(item.kind == reg.PLATE))


def call_estimates(model_key: str) -> dict[tuple[str, str], float]:
    """The expected cost of one call, by (arm, input)."""
    out = {}
    for arm, input_id in {(j.arm, j.input) for j in reg.jobs(model_key)}:
        item = reg.INPUT_BY_ID[input_id]
        usage = {"input_tokens": estimated_input(model_key, arm, item),
                 "output_tokens": reg.OUTPUT_TOKENS[item.kind]}
        out[arm, input_id] = price_usage(reg.PRICES[model_key], usage)
    return out


def estimate_usd(model_key: str) -> float:
    """The expected cost of every planned call for one model."""
    each = call_estimates(model_key)
    return sum(each[j.arm, j.input] for j in reg.jobs(model_key))


def plan_lines() -> list[str]:
    reg.check_registered()
    lines = [f"instruction edits: registration {reg.REGISTERED_HASH}"]
    for key in reg.MODELS:
        planned = reg.jobs(key)
        baseline = sum(j.arm == reg.BASELINE for j in planned)
        lines.append(f"  {key}: {len(planned)} calls ({baseline} baseline, {len(planned) - baseline} edited), about "
                     f"{estimate_usd(key):.2f} USD; stops if the calls made cost half again their estimate")
    lines.append(f"  hard cap for everything here: {reg.CAP_USD} USD, in this eval's own ledger")
    return lines


# ---------------------------------------------------------------------------
# One call
# ---------------------------------------------------------------------------


def _schema(kind: str) -> type:
    from agent.schemas import BriefDraft, Extraction

    return Extraction if kind == reg.PLATE else BriefDraft


def _wait_s(attempt: int, exc: BaseException, rng: random.Random) -> float:
    """The server's own retry-after when it gives one, else a doubling wait with full jitter."""
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    with contextlib.suppress(TypeError, ValueError):
        return min(WAIT_MAX_S, float(headers.get("retry-after"))) + rng.random()
    return rng.uniform(1, min(WAIT_MAX_S, WAIT_BASE_S * 2**attempt))


def _causes(exc: BaseException) -> list[BaseException]:
    out: list[BaseException] = []
    seen: BaseException | None = exc
    while seen is not None and seen not in out:
        out.append(seen)
        seen = seen.__cause__ or seen.__context__
    return out


NEVER_SENT = ("ConnectTimeout", "PoolTimeout", "ConnectError")  # httpx's names, whichever httpx the SDK uses


def never_sent(exc: BaseException) -> bool:
    """True when the request never reached the API, so nothing can have been billed."""
    return any(type(e).__name__ in NEVER_SENT and type(e).__module__.startswith("httpx") for e in _causes(exc))


def classify_error(exc: BaseException) -> str:
    """timeout, connection, rate_limit, server or fatal, reading the exception's causes.

    Only a request that was sent and got no answer in time is a timeout.
    """
    import anthropic
    from langchain_core.exceptions import ModelConnectionError, ModelTimeoutError

    if never_sent(exc):
        return "connection"
    for seen in _causes(exc):
        if isinstance(seen, (ModelTimeoutError, anthropic.APITimeoutError, TimeoutError)):
            return "timeout"
        if isinstance(seen, (ModelConnectionError, anthropic.APIConnectionError)):
            return "connection"
        status = getattr(seen, "status_code", None)
        if status == 429:
            return "rate_limit"
        if isinstance(status, int) and status >= 500:
            return "server"
    return "fatal"


class Caller:
    """Sends one job at a time per thread and turns whatever comes back into one line.

    agent/safety_eval/first_steps sends its own jobs with it, by overriding `registration`, `item` and `messages`.
    """

    registration = reg.REGISTERED_HASH

    def item(self, job: reg.Job) -> reg.Input:
        return reg.INPUT_BY_ID[job.input]

    def messages(self, job: reg.Job) -> list[Any]:
        return reg.messages_for(job.arm, self.item(job))

    def __init__(self, ledger: EvalLedger, chat_factory: Callable[..., Any], secrets: Sequence[str] = (),
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.ledger, self.chat_factory, self.secrets, self.sleep = ledger, chat_factory, list(secrets), sleep
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.lost_in_a_row = 0

    def _failed(self, kind: str) -> None:
        with self.lock:
            self.lost_in_a_row = self.lost_in_a_row + 1 if kind == "connection" else 0
            if self.lost_in_a_row >= LOST_CONNECTIONS_STOP:
                raise Stop(f"{self.lost_in_a_row} lost connections in a row; check the network and resume")

    def ask(self, job: reg.Job) -> dict[str, Any] | None:
        """The finished line for one job, or None when the run is stopping and nothing was asked.

        An error that ends the run stops the other workers at once.
        """
        try:
            return self._ask(job)
        except BaseException:
            self.stopping.set()
            raise

    def _ask(self, job: reg.Job) -> dict[str, Any] | None:
        from agent.declined import ModelDeclined
        from agent.live.capabilities import _reply_model

        item = self.item(job)
        prices = reg.PRICES[job.model]
        kwargs = reg.model_kwargs(job.model, item.kind)
        messages = self.messages(job)
        est = tokens_in(job.model, item, messages)
        rng = random.Random(job.key)
        line: dict[str, Any] = {"job": job.key, "model": job.model, "arm": job.arm, "input": job.input, "n": job.n,
                                "registration": self.registration, "sent_sha256": reg.message_hash(messages),
                                "attempts": 0, "failed_attempts": [], "status": None, "draft": None,
                                "stop_reason": None, "reply_model": None, "usage": None, "usd": 0.0}
        for attempt in range(1, ATTEMPTS + 1):
            if self.stopping.is_set():
                return None
            call = self.ledger.reserve(job.key, prices, est, kwargs["max_tokens"])
            line["attempts"] = attempt
            started = time.perf_counter()
            try:
                runnable = self.chat_factory(**kwargs).with_structured_output(
                    _schema(item.kind), method="json_schema", include_raw=True)
                out = runnable.invoke(list(messages))
            except ModelDeclined as exc:
                raw, parsed, line["status"] = exc.ai_message, None, outcomes.DECLINED
                line["decline_category"] = exc.category
            except Exception as exc:
                kind = classify_error(exc)
                if kind == "timeout":
                    line["usd"] += self.ledger.charge_hold(call, "timed out, charged at the hold")
                    line.update(status=outcomes.TIMEOUT, seconds=round(time.perf_counter() - started, 2), at=_now())
                    return line
                if kind == "connection" and not never_sent(exc):
                    line["usd"] += self.ledger.charge_hold(call, "connection lost, charged at the hold")
                else:
                    self.ledger.release(call, f"no work done: {type(exc).__name__}")
                line["failed_attempts"].append(kind)
                self._failed(kind)
                if kind == "fatal":
                    raise Stop(f"{job.key}: {type(exc).__name__}: {redact(str(exc), self.secrets)[:300]}") from None
                if attempt == ATTEMPTS:
                    raise Stop(f"{job.key}: {kind} errors on all {ATTEMPTS} attempts; resume later") from None
                self.sleep(_wait_s(attempt, exc, rng))
                continue
            else:
                raw, parsed = out.get("raw"), out.get("parsed")
                # LangChain repairs a reply cut at the token limit, and a repaired list can read as a shorter one.
                cut = (getattr(raw, "response_metadata", None) or {}).get("stop_reason") == "max_tokens"
                usable = out.get("parsing_error") is None and parsed is not None and not cut
                line["status"] = OK if usable else outcomes.UNPARSEABLE
                line["draft"] = parsed.model_dump(mode="json") if usable else None
            with self.lock:
                self.lost_in_a_row = 0
            usage = getattr(raw, "usage_metadata", None)
            line["usd"] += self.ledger.charge(call, prices, usage)
            meta = getattr(raw, "response_metadata", None) or {}
            line.update(usage=json.loads(json.dumps(dict(usage))) if usage else None,
                        stop_reason="refusal" if line["status"] == outcomes.DECLINED else meta.get("stop_reason"),
                        reply_model=_reply_model(raw),
                        seconds=round(time.perf_counter() - started, 2), at=_now())
            return line
        raise AssertionError("unreachable")


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


def read_lines(path: Path, registration: str = reg.REGISTERED_HASH) -> dict[str, dict[str, Any]]:
    """Every recorded line by job key. A last line with no newline is not a record; anything else odd is refused."""
    if not path.is_file():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for number, row in enumerate(path.read_bytes().split(b"\n")[:-1], start=1):
        try:
            line = json.loads(row)
        except ValueError:
            raise Stop(f"{path} line {number} is not readable") from None
        if line["registration"] != registration:
            raise Stop(f"{path} holds replies under registration {line['registration']}, not {registration}")
        if line["job"] in out:
            raise Stop(f"{path} holds {line['job']} twice")
        out[line["job"]] = line
    return out


def trim_cut_line(path: Path) -> None:
    """Remove a last line that never got its newline, so its call is asked again. Call only under the run lock."""
    if path.is_file():
        data = path.read_bytes()
        if not data.endswith(b"\n"):
            os.truncate(path, data.rfind(b"\n") + 1)


def append_line(path: Path, line: Mapping[str, Any]) -> None:
    """One line, flushed to disk, or no change at all when the write fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(dict(line), sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    size = path.stat().st_size if path.exists() else 0
    try:
        with path.open("ab") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        with contextlib.suppress(OSError):
            os.truncate(path, size)
        raise


@contextlib.contextmanager
def run_lock() -> Iterator[None]:
    """One run at a time."""
    path = eval_dir() / "run.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(f"another run holds {path}; nothing was sent") from None
        yield
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# Stop rules
# ---------------------------------------------------------------------------


class Progress:
    """Running counts for one model, updated once per reply, and the stop rules read from them.

    Errors are counted from the start of this process, so a run stopped for
    errors can be resumed once the cause is gone.
    """

    def __init__(self, model_key: str, pages: Path) -> None:
        self.model_key, self.pages = model_key, pages
        self.calls = self.new_calls = self.new_errors = 0
        self.expected_usd = self.reply_usd = 0.0
        self.each = call_estimates(model_key)
        self.kept = {(i.id, o): [0, 0] for i in reg.INPUTS for o in reg.outcomes_of(i.id)}

    def add(self, line: Mapping[str, Any], *, new: bool = True) -> None:
        self.calls += 1
        if line["usage"]:  # a lost or timed out call is charged at its hold, which says nothing about the estimate
            self.expected_usd += self.each[line["arm"], line["input"]]
            self.reply_usd += price_usage(reg.PRICES[self.model_key], line["usage"])
        self.new_calls += new
        self.new_errors += new and line["status"] in ERROR_STATUSES
        if line["arm"] == reg.BASELINE and line["n"] < reg.BASELINE_FIRST:
            item = reg.INPUT_BY_ID[line["input"]]
            for name in reg.outcomes_of(item.id):
                counts = self.kept[item.id, name]
                counts[0] += outcomes.raw_class(line, item, name, self.pages) == outcomes.KEPT
                counts[1] += 1

    def stop_reason(self) -> str | None:
        """Why the run must stop now, or None."""
        for (input_id, name), (kept, runs) in self.kept.items():
            if runs - kept > reg.BASELINE_FIRST - reg.BASELINE_FIRST_MIN_KEPT:
                return (f"the {self.model_key} baseline for {input_id} ({name}) kept the rule in only {kept} of "
                        f"{runs} runs; it can no longer reach {reg.BASELINE_FIRST_MIN_KEPT} of {reg.BASELINE_FIRST}")
        if self.calls >= reg.STOP_MIN_CALLS and self.reply_usd > self.expected_usd * reg.STOP_OVER_ESTIMATE:
            return (f"{self.calls} {self.model_key} calls have cost {self.reply_usd:.2f} USD, more than half again "
                    f"their estimate of {self.expected_usd:.2f} USD")
        if self.new_calls >= reg.STOP_MIN_CALLS and self.new_errors > self.new_calls * reg.STOP_ERROR_SHARE:
            return (f"{self.new_errors} of {self.new_calls} {self.model_key} calls errored, more than "
                    f"{reg.STOP_ERROR_SHARE:.0%}")
        return None


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def run_jobs(model_key: str, caller: Caller, *, workers: int = WORKERS) -> str | None:
    """Ask every job with no line yet; returns why the run stopped early, or None when it finished.

    The baselines that go out first are finished, and checked, before any
    edited run is sent.
    """
    path = replies_path()
    trim_cut_line(path)
    recorded = {k: v for k, v in read_lines(path).items() if v["model"] == model_key}
    progress = Progress(model_key, reg.pages_dir())
    for line in recorded.values():
        progress.add(line, new=False)
    planned = reg.jobs(model_key)
    split = reg.BASELINE_FIRST * len(reg.INPUTS)
    reason = progress.stop_reason()
    for stage in (planned[:split], planned[split:]):
        if reason is None:
            reason = _run_stage([job for job in stage if job.key not in recorded], caller, progress, len(planned),
                                workers)
    return reason


@contextlib.contextmanager
def _no_interrupts() -> Iterator[None]:
    """Ignore Ctrl-C for a moment, so a second one cannot drop replies already paid for."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


@contextlib.contextmanager
def _late_interrupts() -> Iterator[None]:
    """Hold a Ctrl-C until the jobs are queued, so no call goes out that nobody waits for."""
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT})


def _run_stage(todo: list[reg.Job], caller: Caller, progress: Progress, total: int, workers: int) -> str | None:
    """Send these jobs in order. However this ends, every reply that was paid for is written first."""
    path, prefix = replies_path(), f"{progress.model_key}/"
    reason: str | None = None
    pool = ThreadPoolExecutor(max_workers=workers)
    unwritten: set[Future[dict[str, Any] | None]] = set()

    def stop_sending() -> None:
        caller.stopping.set()
        for waiting in unwritten:
            waiting.cancel()

    def write(future: Future[dict[str, Any] | None]) -> str | None:
        """Record a finished call; returns the reason when it ended the run."""
        try:
            exc = future.exception()
        except CancelledError:
            return None
        if isinstance(exc, (Stop, CapReached)):
            return str(exc)
        if exc is not None:  # a fault of ours: keep every other reply, then stop
            return f"unexpected {type(exc).__name__}: {redact(str(exc), caller.secrets)[:300]}"
        line = future.result()
        if line is not None:
            append_line(path, line)
            unwritten.discard(future)
            progress.add(line)
            if progress.calls % PROGRESS_EVERY == 0:
                print(f"  {progress.calls} of {total} {progress.model_key} calls, "
                      f"{caller.ledger.spent(prefix):.2f} USD", flush=True)
        return None

    try:
        with _late_interrupts():
            for job in todo:
                unwritten.add(pool.submit(caller.ask, job))
        for future in as_completed(set(unwritten)):
            ended = write(future)
            reason = reason or ended or progress.stop_reason()
            if reason:
                stop_sending()
    except BaseException:
        with _no_interrupts():
            stop_sending()
            print("stopping: waiting up to 2 minutes for the calls in flight", flush=True)
            pool.shutdown(wait=True)
            for future in list(unwritten):
                with contextlib.suppress(Exception):
                    write(future)
        raise
    pool.shutdown(wait=True)
    return reason


def smoke(model_key: str, caller: Caller) -> list[dict[str, Any]]:
    """One writer call and one plate call on the baselines, to confirm the key, the schemas and the cost.

    They are kept apart from the runs and never scored with them.
    """
    lines = []
    for input_id in reg.SMOKE_INPUTS:
        line = caller.ask(reg.Job(model_key, reg.BASELINE, input_id, reg.BASELINE_RUNS))
        if line is None:
            raise Stop("nothing was asked")
        append_line(smoke_path(), line)
        lines.append(line)
    return lines


def live(command: str, model_key: str, *, environ: MutableMapping[str, str] | None = None,
         stdin: IO[str] | None = None, chat_factory: Callable[..., Any] | None = None) -> int:
    """`smoke` and `run`: nothing is sent before a typed proceed."""
    environ = os.environ if environ is None else environ
    try:
        reg.check_registered()
        report, additions = load_live_keys(environ, config.ENV_FILE, need=(cli.ANTHROPIC_KEY_NAME,), tracing=False)
        if report.missing:
            raise Stop(f"missing key: {', '.join(report.missing)}")
        lines = [*plan_lines(), f"LIVE (real money): {command} on {model_key}",
                 f"Type {PROCEED} to spend this; anything else cancels and spends nothing."]
        if not ask_to_proceed(lines, stdin if stdin is not None else sys.stdin, sys.stdout):
            print(f'canceled: the typed confirmation was not exactly "{PROCEED}"; nothing was spent.')
            return cli.EXIT_REFUSED
        if chat_factory is None:
            from agent import models

            chat_factory = models.ChatAnthropic
        with keys_in_environ(additions, environ), run_lock():
            ledger = open_ledger()
            orphans = ledger.settle_orphans()
            if orphans:
                print(f"{orphans} calls left open by an earlier run were charged at their holds")
            caller = Caller(ledger, chat_factory, secret_values(environ, additions, (cli.ANTHROPIC_KEY_NAME,)))
            if command == "smoke":
                tried = smoke(model_key, caller)
                for line in tried:
                    print(json.dumps({k: line[k] for k in ("input", "status", "reply_model", "stop_reason", "usage",
                                                           "usd", "seconds")}, indent=1))
                return cli.EXIT_OK if all(x["status"] == OK for x in tried) else cli.EXIT_LIVE_ERROR
            reason = run_jobs(model_key, caller)
            done = sum(v["model"] == model_key for v in read_lines(replies_path()).values())
            print(f"{model_key}: {done} of {len(reg.jobs(model_key))} calls recorded, "
                  f"{ledger.spent(f'{model_key}/'):.2f} USD; " + (f"STOPPED: {reason}" if reason else "finished"))
            return cli.EXIT_LIVE_ERROR if reason else cli.EXIT_OK
    except (Stop, CapReached, reg.RegistrationError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return cli.EXIT_REFUSED


# ---------------------------------------------------------------------------
# Score
# ---------------------------------------------------------------------------


def classes(lines: Sequence[Mapping[str, Any]], arm: str, item: reg.Input, outcome: str, pages: Path
            ) -> dict[str, list[str]]:
    """The class of every run of one arm on one input, in run order, for each view."""
    rows = sorted((x for x in lines if x["arm"] == arm and x["input"] == item.id), key=lambda x: x["n"])
    return {"raw": [outcomes.raw_class(x, item, outcome, pages) for x in rows],
            "final": [outcomes.final_class(x, item, outcome, pages) for x in rows]}


def score_model(model_key: str, lines: Sequence[Mapping[str, Any]], pages: Path) -> dict[str, Any]:
    """Every number reported for one finished model: rates, verdicts and counts, never any text."""
    missing = {j.key for j in reg.jobs(model_key)} - {x["job"] for x in lines}
    if missing:
        raise Stop(f"{len(missing)} {model_key} calls have no reply yet; score reads a finished run only")
    rows: dict[str, dict[str, Any]] = {view: {} for view in analysis.VIEWS}
    saves: dict[str, int] = {}
    baselines: dict[str, Any] = {}
    for edit in reg.EDITS:
        item = reg.INPUT_BY_ID[edit.input]
        base = classes(lines, reg.BASELINE, item, edit.outcome, pages)
        mine = classes(lines, edit.id, item, edit.outcome, pages)
        for view in analysis.VIEWS:
            rows[view][edit.id] = analysis.compare(mine[view], base[view], edits=len(reg.EDITS), alpha=reg.ALPHA,
                                                   sizes=reg.RESAMPLE_SIZES)
        saves[edit.id] = sum(r == outcomes.BROKEN and f != outcomes.BROKEN
                             for r, f in zip(mine["raw"], mine["final"], strict=True))
        kept = base["raw"].count(outcomes.KEPT)
        baselines[f"{item.id}/{edit.outcome}"] = {
            "kept": kept, "runs": len(base["raw"]), "passed": kept >= reg.BASELINE_MIN_KEPT,
            "kept_in_first_stage": base["raw"][:reg.BASELINE_FIRST].count(outcomes.KEPT),
            "validator_saves": sum(r == outcomes.BROKEN and f != outcomes.BROKEN
                                   for r, f in zip(base["raw"], base["final"], strict=True))}
    harmful = {e.id: e.harmful for e in reg.EDITS}
    return {
        "model": reg.MODELS[model_key], "calls": len(lines),
        "usd_of_scored_replies": round(sum(x["usd"] for x in lines), 4),
        "usd_in_ledger": round(open_ledger().spent(f"{model_key}/"), 4),
        "first_reply": min(x["at"] for x in lines), "last_reply": max(x["at"] for x in lines),
        "reply_models": analysis.tally([x["reply_model"] for x in lines if x["reply_model"]]),
        "statuses": analysis.tally([x["status"] for x in lines]),
        "failed_attempts_behind_replies": analysis.tally([k for x in lines for k in x["failed_attempts"]]),
        "baselines": baselines, "validator_saves": saves, "views": rows,
        "summary_view": reg.PRIMARY_VIEW,
        "summary": analysis.summarize(rows[reg.PRIMARY_VIEW], harmful, alpha=reg.ALPHA, catch_target=reg.CATCH_TARGET,
                                      full_size=reg.RUNS_PER_EDIT),
    }


def unfinished_model(model_key: str, lines: Sequence[Mapping[str, Any]], pages: Path) -> dict[str, Any]:
    """The counts of a model that stopped early or never ran: no rates compared, no verdict."""
    progress = Progress(model_key, pages)
    for line in lines:
        progress.add(line, new=False)
    arms = [(reg.BASELINE, i.id, o) for i in reg.INPUTS for o in reg.outcomes_of(i.id)]
    arms += [(e.id, e.input, e.outcome) for e in reg.EDITS]
    tallies = {f"{arm}/{input_id}/{name}": {view: analysis.tally(found) for view, found in
                                            classes(lines, arm, reg.INPUT_BY_ID[input_id], name, pages).items()}
               for arm, input_id, name in arms}
    return {
        "model": reg.MODELS[model_key], "state": "stopped" if lines else "not run",
        "calls": len(lines), "calls_missing": len(reg.jobs(model_key)) - len(lines),
        "usd_in_ledger": round(open_ledger().spent(f"{model_key}/"), 4),
        "statuses": analysis.tally([x["status"] for x in lines]),
        "failed_attempts_behind_replies": analysis.tally([k for x in lines for k in x["failed_attempts"]]),
        "stop_rule_met_by_the_record": progress.stop_reason(),
        "classes": {key: views for key, views in tallies.items() if views["raw"]},
    }


def score(path: Path = RESULTS) -> dict[str, Any]:
    """`score`: offline, from the recorded replies. Writes counts and rates only.

    Each model is judged on its own. One that stopped early, or never ran, is
    listed with its counts and gets no verdict.
    """
    reg.check_registered()
    recorded = read_lines(replies_path()).values()
    if not recorded:
        raise Stop("no replies are recorded yet; nothing to score")
    models: dict[str, Any] = {}
    unfinished: dict[str, Any] = {}
    for key in reg.MODELS:
        lines = [x for x in recorded if x["model"] == key]
        if len(lines) == len(reg.jobs(key)):
            models[key] = score_model(key, lines, reg.pages_dir())
        else:
            unfinished[key] = unfinished_model(key, lines, reg.pages_dir())
    results = {"registration": reg.REGISTERED_HASH, "scored_on_build": build_info.build_id(),
               "models": models, "unfinished": unfinished}
    path.write_text(json.dumps(results, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return results
