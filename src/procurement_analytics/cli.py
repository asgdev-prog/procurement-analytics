"""Single command line for reproducible generation, validation, ETL and reporting."""

import argparse
import json
import logging
from datetime import date
from pathlib import Path

import psycopg
from sqlalchemy.exc import SQLAlchemyError

from .audit import prune_audit, recover_runs
from .bi import export_bi
from .database import connect, init_db
from .extract import extract
from .migrations import migrate, revision
from .model import END_DATE
from .pipeline import PipelineError, run_etl
from .quality import validate
from .settings import load_settings
from .report import report
from .synthetic import DEFAULT_SEED, SCENARIOS, generate


def nonnegative_int(value: str) -> int:
    result = int(value)
    if result < 0:
        raise argparse.ArgumentTypeError("seed must be non-negative")
    return result


def generation_args(command: argparse.ArgumentParser) -> None:
    command.add_argument("--mode", choices=SCENARIOS, default="demo")
    command.add_argument("--seed", type=nonnegative_int, default=DEFAULT_SEED)
    command.add_argument("--output", type=Path, help="new dataset directory (default: data/<mode>)")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="procurement", description="Synthetic procurement analytics")
    root.add_argument("--version", action="version", version="%(prog)s 0.3.0-beta.1")
    commands = root.add_subparsers(dest="command", required=True)
    generation_args(commands.add_parser("generate", help="create reference and corrupted inputs"))
    commands.add_parser("init-db", help="install the current database schema")
    commands.add_parser("migrate", help="apply pending database revisions")
    commands.add_parser("db-version", help="show the database schema revision")
    recovery = commands.add_parser("audit-recover", help="find or mark interrupted ETL runs")
    recovery.add_argument("--older-than-minutes", type=nonnegative_int, default=60)
    cleanup = commands.add_parser("audit-prune", help="preview or prune expired audit data")
    cleanup.add_argument("--days", type=nonnegative_int, default=90)
    for command in (recovery, cleanup):
        command.add_argument("--apply", action="store_true", help="commit changes (default is dry-run)")
    export = commands.add_parser("bi-export", help="export a full, monthly, or dated BI snapshot")
    export.add_argument("--output", type=Path, required=True)
    scope = export.add_mutually_exclusive_group()
    scope.add_argument("--full", action="store_true", help="export the whole snapshot (default)")
    scope.add_argument("--month", type=date.fromisoformat, help="first day of the observation month")
    scope.add_argument("--start", type=date.fromisoformat, help="inclusive range start; use with --end")
    export.add_argument("--end", type=date.fromisoformat, help="inclusive range end; use with --start")
    for name, help_text in (
        ("etl", "archive and publish a validated snapshot"),
        ("validate", "check an input snapshot without PostgreSQL"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--source", type=Path, default=Path("data/demo/incoming"))
        if name == "etl":
            command.add_argument("--override-reason", help="document an exception to soft publication limits")
    reporting = commands.add_parser("report", help="compute KPIs on the current snapshot")
    reporting.add_argument("--fulfillment-as-of", type=date.fromisoformat, default=END_DATE)
    reporting.add_argument("--detail-limit", type=nonnegative_int, default=50)
    generation_args(commands.add_parser("run-all", help="generate, initialize, ingest and report"))
    return root


def execute(args: argparse.Namespace) -> dict:
    if args.command in {"generate", "run-all"}:
        target = args.output or Path("data") / args.mode
    if args.command == "generate":
        return generate(target, args.mode, args.seed)
    settings = load_settings()
    if args.command == "validate":
        return validate(extract(args.source), settings.quality).summary()

    engine = connect()
    try:
        if args.command in {"init-db", "migrate"}:
            return {"status": "initialized", "schema_revision": migrate(engine)}
        if args.command == "db-version":
            with engine.connect() as connection:
                return {"schema_revision": revision(connection)}
        if args.command == "audit-recover":
            return recover_runs(engine, args.older_than_minutes, args.apply)
        if args.command == "audit-prune":
            return prune_audit(engine, args.days, args.apply)
        if args.command == "bi-export":
            return export_bi(engine, args.output, args.month, start=args.start, end=args.end,
                             analytics=settings.analytics)
        if args.command == "etl":
            return run_etl(engine, args.source, settings, args.override_reason)
        if args.command == "report":
            return report(engine, args.fulfillment_as_of, settings.analytics, args.detail_limit)

        init_db(engine)
        counts = generate(target, args.mode, args.seed)
        load = run_etl(engine, target / "incoming", settings)
        return {"generation": counts, "etl": load, "report": report(engine, analytics=settings.analytics)}
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parser().parse_args(argv)
    try:
        result = execute(args)
    except (OSError, ValueError, PipelineError) as error:
        logging.error("%s", error)
        return 1
    except (SQLAlchemyError, psycopg.Error) as error:
        sqlstate = getattr(getattr(error, "orig", error), "sqlstate", None)
        logging.error("PostgreSQL operation failed (%s). Check DATABASE_URL, schema, and permissions.",
                      sqlstate or type(error).__name__)
        return 1
    print(json.dumps(result, ensure_ascii=True, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
