"""Command line entry point: `uv run runmortem --help`."""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from runmortem import bench, db, demo, logs, pubsub, worker
from runmortem.run_dir import load_event
from runmortem.settings import get_settings


def _setup(_: argparse.Namespace) -> int:
    settings = get_settings()
    db.migrate(settings.database_url)
    pubsub.ensure_topology(settings)
    print(f"database migrated; topic '{settings.runs_topic}' and subscription ready")
    return 0


def _publish(args: argparse.Namespace) -> int:
    settings = get_settings()
    event = load_event(args.run_dir)
    message_id = pubsub.publish_run_completed(settings, event)
    print(
        f"published run_id={event.run_id} attempt={event.attempt} "
        f"attempt_id={event.attempt_id} message_id={message_id}"
    )
    return 0


def _bench(args: argparse.Namespace) -> int:
    settings = get_settings()
    target = bench.Target(
        url=args.target,
        model=args.model,
        backend=args.backend,
        backend_version=args.backend_version,
        hardware=args.hardware,
    )
    cells = bench.plan_cells(
        target,
        concurrencies=args.concurrency,
        prompt_tokens=args.prompt_tokens,
        output_tokens=args.output_tokens,
        max_requests=args.max_requests,
    )
    sweep_id = args.sweep_id or datetime.now(UTC).strftime("sweep-%Y%m%d-%H%M%S")

    def report(run_dir: Path) -> None:
        event = load_event(run_dir)
        line = f"{run_dir.name}: {event.status}"
        if not args.no_publish:
            pubsub.publish_run_completed(settings, event)
            line += " (published)"
        print(line)

    bench.run_sweep(
        out_root=args.out,
        sweep_id=sweep_id,
        target=target,
        cells=cells,
        repeats=args.repeats,
        guidellm=settings.guidellm_command,
        server_log=args.server_log,
        timeout_s=settings.bench_timeout_s,
        on_run=report,
    )
    print(f"sweep {sweep_id} finished")
    return 0


def _concurrencies(value: str) -> list[int]:
    levels = [int(v) for v in value.split(",") if v.strip()]
    if not levels or min(levels) < 1:
        raise argparse.ArgumentTypeError("expected positive integers, e.g. 1,2,4")
    return levels


def _demo(args: argparse.Namespace) -> int:
    demo.run_demo(get_settings(), out_root=args.out, ollama_model=args.ollama)
    return 0


def _worker(_: argparse.Namespace) -> int:
    worker.run_until_signalled(get_settings())
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="runmortem")
    commands = parser.add_subparsers(required=True)

    setup = commands.add_parser("setup", help="apply migrations and create Pub/Sub topology")
    setup.set_defaults(handler=_setup)

    publish = commands.add_parser("publish", help="publish a finished run as run.completed")
    publish.add_argument("run_dir", type=Path, help="directory with run.json and artifacts")
    publish.set_defaults(handler=_publish)

    b = commands.add_parser("bench", help="run a sweep with GuideLLM and publish each run")
    b.add_argument("--target", required=True, help="OpenAI-compatible base URL")
    b.add_argument("--model", required=True)
    b.add_argument("--backend", choices=["ollama", "vllm", "mock"], required=True)
    b.add_argument("--backend-version", default="unknown")
    b.add_argument("--hardware", default="cpu", help="e.g. cpu, '1x T4'")
    b.add_argument("--concurrency", type=_concurrencies, default=[1], help="e.g. 1,2,4")
    b.add_argument("--repeats", type=int, default=1)
    b.add_argument("--max-requests", type=int, default=5)
    b.add_argument("--prompt-tokens", type=int, default=32, help="prompt length in words")
    b.add_argument("--output-tokens", type=int, default=16)
    b.add_argument("--sweep-id", help="reuse an id to resume a sweep (default: timestamped)")
    b.add_argument("--out", type=Path, default=Path("runs"), help="where run directories go")
    b.add_argument("--server-log", type=Path, help="growing server log to slice per run")
    b.add_argument("--no-publish", action="store_true", help="only write run directories")
    b.set_defaults(handler=_bench)

    d = commands.add_parser(
        "demo", help="start services, run a short sweep, show the stored runs (one command)"
    )
    d.add_argument("--ollama", metavar="MODEL", help="benchmark a real model, e.g. qwen2.5:0.5b")
    d.add_argument("--out", type=Path, default=Path("runs"))
    d.set_defaults(handler=_demo)

    work = commands.add_parser("worker", help="consume run.completed and store runs (Ctrl+C stops)")
    work.set_defaults(handler=_worker)

    args = parser.parse_args(argv)
    logs.configure()
    handler = args.handler
    result: int = handler(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
