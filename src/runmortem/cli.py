"""Command line entry point: `uv run runmortem --help`."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from runmortem import db, logs, pubsub, worker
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

    work = commands.add_parser("worker", help="consume run.completed and store runs (Ctrl+C stops)")
    work.set_defaults(handler=_worker)

    args = parser.parse_args(argv)
    logs.configure()
    handler = args.handler
    result: int = handler(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
