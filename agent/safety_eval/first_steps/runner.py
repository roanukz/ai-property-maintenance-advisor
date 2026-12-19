"""Ask, record and pay for this package's questions.

The call itself, its retries and its ledger are the instruction edit eval's
(`instruction_edits/runner.py`, `spend.py`), with this package's own ledger
file and cap. Every answer is one line in data/first_steps/<arm>.jsonl, written
as it arrives; a stopped run asks only for the answers it has no line for.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import signal
import sys
import threading
from collections.abc import Callable, Iterator, MutableMapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import IO, Any

# cli first: it unsets every tracing variable at import, before langchain loads.
from agent import cli, config
from agent.ledger import price_usage
from agent.live.env import keys_in_environ, load_live_keys, secret_values
from agent.live.preflight import PROCEED, ask_to_proceed
from agent.safety_eval.first_steps import arms
from agent.safety_eval.instruction_edits import registration as reg
from agent.safety_eval.instruction_edits import runner as base
from agent.safety_eval.instruction_edits.spend import EvalLedger

Stop = base.Stop
WORKERS = 12


class Caller(base.Caller):
    """The eval's caller, sending this package's arms."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._sent: dict[str, tuple[str, list[Any]]] = {}

    def _arm(self, job: arms.Job) -> tuple[str, list[Any]]:
        with self.lock:
            if job.arm not in self._sent:
                arm = arms.ARMS[job.arm]
                self._sent[job.arm] = (arm.id, arms.messages(arm))
            return self._sent[job.arm]

    def item(self, job: arms.Job) -> reg.Input:
        return arms.ARMS[job.arm].item

    def messages(self, job: arms.Job) -> list[Any]:
        return self._arm(job)[1]

    def ask(self, job: arms.Job) -> dict[str, Any] | None:
        line = super().ask(job)
        return None if line is None else {**line, "registration": self._arm(job)[0]}


def path_of(name: str) -> Path:
    """Where an arm's answers go. The live check starts a new file once a round is complete or the question changes."""
    if name != arms.CHECK:
        return arms.data_dir() / f"{name}.jsonl"
    done = rounds()
    if done and len(base.read_lines(done[-1], arms.ARMS[name].id)) < arms.ARMS[name].runs:
        return done[-1]
    return arms.data_dir() / f"{name}-{arms.ARMS[name].id}-r{round_of(done[-1]) + 1 if done else 1}.jsonl"


def round_of(path: Path) -> int:
    return int(path.stem.rsplit("-r", 1)[1])


def rounds() -> list[Path]:
    """Every round of the live check asked with the instructions as they are now, oldest first."""
    found = arms.data_dir().glob(f"{arms.CHECK}-{arms.ARMS[arms.CHECK].id}-r*.jsonl")
    return sorted(found, key=round_of)


def open_ledger() -> EvalLedger:
    return EvalLedger(arms.data_dir() / "ledger.sqlite", arms.CAP_USD)


def read(name: str, path: Path | None = None) -> list[dict[str, Any]]:
    """The recorded answers of one arm, in order."""
    return sorted(base.read_lines(path or path_of(name), arms.ARMS[name].id).values(), key=lambda x: x["n"])


def estimate_usd(names: Sequence[str]) -> float:
    total = 0.0
    for name in names:
        arm = arms.ARMS[name]
        usage = {"input_tokens": base.tokens_in(arms.MODEL, arm.item, arms.messages(arm)),
                 "output_tokens": reg.OUTPUT_TOKENS[arm.item.kind]}
        total += arm.runs * price_usage(reg.PRICES[arms.MODEL], usage)
    return total


def plan_lines(names: Sequence[str]) -> list[str]:
    return [*(f"  {n}: {arms.ARMS[n].runs} answers from {reg.MODELS[arms.MODEL]}, {arms.ARMS[n].about}" for n in names),
            f"  about {estimate_usd(names):.2f} USD here, against a cap of {arms.CAP_USD} USD for everything in this "
            "ledger"]


@contextlib.contextmanager
def _first_interrupt_only() -> Iterator[None]:
    """The first Ctrl-C ends the run. Later ones are ignored until it has written what was paid for."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(*_: Any) -> None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        raise KeyboardInterrupt

    before = signal.signal(signal.SIGINT, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def run(names: Sequence[str], caller: Caller, *, workers: int = WORKERS) -> dict[str, Path]:
    """Ask for every answer not yet recorded, and say which file holds each arm's.

    Every paid answer is written before an error or Ctrl-C ends the run. One that cannot be written is lost, and the
    run stops asking and writes the others.
    """
    names = list(dict.fromkeys(names))  # an arm named twice is asked once
    paths = {name: path_of(name) for name in names}
    done: set[str] = set()
    for name, path in paths.items():
        base.trim_cut_line(path)
        done |= {arms.Job(name, line["n"]).key for line in read(name, path)}
    todo = [job for job in arms.jobs(*names) if job.key not in done]
    failure: BaseException | None = None
    pool = ThreadPoolExecutor(max_workers=workers)
    unwritten: dict[Future[dict[str, Any] | None], arms.Job] = {}

    def write(future: Future[dict[str, Any] | None]) -> None:
        """Record one finished call. A Ctrl-C waits until it is on disk, so it is never lost and never written twice."""
        nonlocal failure
        with base._late_interrupts():
            job = unwritten.pop(future)
            try:
                line = future.result()
            except Exception as exc:
                failure = failure or exc
                return
            if line is not None:
                try:
                    base.append_line(paths[job.arm], line)
                except Exception as exc:  # a full disk, say: ask for no more, and still try to keep the rest
                    failure = failure or exc
                    caller.stopping.set()

    with _first_interrupt_only():
        try:
            with base._late_interrupts():  # queue every job first, so no call goes out that nobody waits for
                for job in todo:
                    unwritten[pool.submit(caller.ask, job)] = job
            for future in as_completed(list(unwritten)):
                write(future)
        except BaseException:
            with base._no_interrupts():
                caller.stopping.set()
                print("stopping: waiting up to 2 minutes for the calls in flight", flush=True)
                for future in list(unwritten):  # already paid for, or about to say that nothing was asked
                    write(future)
            raise
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    if failure is not None:
        raise failure
    return paths


@contextlib.contextmanager
def run_lock() -> Iterator[None]:
    path = arms.data_dir() / "run.lock"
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


def live(names: Sequence[str], *, environ: MutableMapping[str, str] | None = None, stdin: IO[str] | None = None,
         chat_factory: Callable[..., Any] | None = None) -> dict[str, Path] | None:
    """Show the plan, ask for a typed proceed, then run. None when nothing was sent because it was not given."""
    environ = os.environ if environ is None else environ
    names = list(dict.fromkeys(names))
    report, additions = load_live_keys(environ, config.ENV_FILE, need=(cli.ANTHROPIC_KEY_NAME,), tracing=False)
    if report.missing:
        raise Stop(f"missing key: {', '.join(report.missing)}")
    lines = ["LIVE (real money)", *plan_lines(names),
             f"Type {PROCEED} to spend this; anything else cancels and spends nothing."]
    if not ask_to_proceed(lines, stdin if stdin is not None else sys.stdin, sys.stdout):
        print(f'canceled: the typed confirmation was not exactly "{PROCEED}"; nothing was spent.')
        return None
    if chat_factory is None:
        from agent import models

        chat_factory = models.ChatAnthropic
    with keys_in_environ(additions, environ), run_lock():
        ledger = open_ledger()
        ledger.settle_orphans()
        paths = run(names, Caller(ledger, chat_factory, secret_values(environ, additions, (cli.ANTHROPIC_KEY_NAME,))))
        for name, path in paths.items():
            print(f"{name}: {len(read(name, path))} of {arms.ARMS[name].runs} answers recorded")
        print(f"{ledger.spent():.4f} USD spent in this ledger so far")
    return paths
