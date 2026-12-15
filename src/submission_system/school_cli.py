"""Persistent Python Core CLI for labs 3 and 4."""
import argparse
import asyncio
import json
from pathlib import Path
import sqlite3
import sys
from contextlib import nullcontext

from submission_system.execution import JobRunner, QueueFullError, CrashInjected
from submission_system.storage import SQLiteRepository, ConflictError
from submission_system.validation import parse_submission_json, SubmissionInputError
from submission_system.ownership import owner_lock


async def execute(args, repo: SQLiteRepository) -> dict:
    config = json.loads(Path(args.config).read_text(encoding="utf-8")) if args.config else {}
    async with JobRunner(repo,args.concurrency,args.queue_limit,args.log) as runner:
        if args.command == "analyze":
            job = runner.enqueue(args.submission_id,args.analyzer,config,args.key)
            await runner.join()
            return repo.job(job["job_id"])
        if args.command == "batch":
            ids = [row[0] for row in repo.connection.execute("SELECT submission_id FROM submissions ORDER BY submission_id")]
            for sid in ids:
                while True:
                    try:
                        runner.enqueue(sid,args.analyzer,config,f"{args.key_prefix}:{sid}")
                        break
                    except QueueFullError:
                        await runner.join()
            await runner.join()
            return repo.diagnostics()
        if args.command == "demo-cancel":
            job = runner.enqueue(args.submission_id,"length",{"hang":True,"timeout":30},args.key)
            await runner.started[job["job_id"]].wait()
            runner.cancel(job["job_id"])
            await runner.join()
            return repo.job(job["job_id"])
        if args.crash_at:
            pending = repo.recover()
            if not pending:
                raise ValueError("no pending jobs")
            await runner.execute(pending[0],args.crash_at)
        else:
            await runner.resume()
            await runner.join()
        return repo.diagnostics()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Учебная система сдач: ЛР1-4 Python Core")
    parser.add_argument("--db",default="school.sqlite3")
    subs = parser.add_subparsers(dest="command",required=True)
    submit = subs.add_parser("submit")
    submit.add_argument("file")
    for name in ("analyze","enqueue","batch","run","demo-cancel"):
        sub = subs.add_parser(name)
        if name in {"analyze","enqueue","demo-cancel"}:
            sub.add_argument("submission_id")
            sub.add_argument("--key",required=True)
        if name == "batch":
            sub.add_argument("--key-prefix",required=True)
        sub.add_argument("--analyzer",default="length")
        sub.add_argument("--config")
        sub.add_argument("--concurrency",type=int,default=3)
        sub.add_argument("--queue-limit",type=int,default=20)
        sub.add_argument("--log",default="logs/jobs.jsonl")
        if name == "run":
            sub.add_argument("--crash-at",choices=["after_compute","after_commit"])
    for name in ("status","report","cancel"):
        sub = subs.add_parser(name)
        sub.add_argument("job_id")
    subs.add_parser("diagnostics")
    decision = subs.add_parser("decide")
    decision.add_argument("report_id")
    decision.add_argument("--teacher",required=True)
    decision.add_argument("--outcome",required=True,choices=["no_issue","needs_clarification","policy_violation"])
    decision.add_argument("--rationale",default="")
    decisions = subs.add_parser("decisions")
    decisions.add_argument("report_id")
    backup = subs.add_parser("backup")
    backup.add_argument("target")
    restore = subs.add_parser("restore")
    restore.add_argument("source")
    return parser


def dispatch() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "restore":
            if not Path(args.source).is_file() or Path(args.source).resolve()==Path(args.db).resolve():
                raise ValueError("invalid backup source")
            if Path(args.db).exists():
                raise ValueError("restore requires a new target --db; existing data is not overwritten")
            with sqlite3.connect(args.source) as source, sqlite3.connect(args.db) as target:
                if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("corrupt backup")
                source.backup(target)
            result = {"restored":args.db}
        else:
            with SQLiteRepository(args.db) as repo:
                if args.command == "submit":
                    result = {"accepted":[],"duplicate":[],"errors":[]}
                    with Path(args.file).open(encoding="utf-8") as stream:
                        for line_no,line in enumerate(stream,1):
                            if not line.strip():
                                continue
                            try:
                                stored = repo.add(parse_submission_json(line))
                                if stored.status == "conflict":
                                    result["errors"].append({"line":line_no,"code":"id_conflict","field":"submission_id","message":"ID conflict"})
                                else:
                                    result[stored.status].append(stored.submission.submission_id)
                            except SubmissionInputError as exc:
                                result["errors"].append({"line":line_no,**vars(exc.error)})
                elif args.command in {"analyze","batch","run","demo-cancel"}:
                    result = asyncio.run(execute(args,repo))
                elif args.command == "enqueue":
                    from submission_system.execution import validate_config
                    config = json.loads(Path(args.config).read_text(encoding="utf-8")) if args.config else {}
                    validate_config(config)
                    result = repo.create_job(args.submission_id,args.analyzer,config,args.key)
                elif args.command == "status":
                    result = repo.job(args.job_id)
                elif args.command == "report":
                    result = repo.report(args.job_id)
                    if result is None:
                        raise ValueError("report is not available")
                elif args.command == "cancel":
                    if repo.job(args.job_id)["status"] == "running":
                        raise ValueError("running cancellation uses the owning runner; see demo-cancel")
                    repo.finish(args.job_id,"cancelled","cancelled_before_start")
                    result = repo.job(args.job_id)
                elif args.command == "decide":
                    result = {"decision_id":repo.decide(args.report_id,args.teacher,args.outcome,args.rationale)}
                elif args.command == "decisions":
                    result = repo.decisions(args.report_id)
                elif args.command == "backup":
                    repo.backup(args.target)
                    result = {"backup":args.target}
                else:
                    result = repo.diagnostics()
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except CrashInjected as exc:
        print(json.dumps({"crash_simulated":str(exc),"recovery":"school --db <same-db> run"}))
        raise SystemExit(3)
    except (OSError,ValueError,KeyError,RuntimeError,sqlite3.Error) as exc:
        parser.exit(2,f"error: {type(exc).__name__}: {exc}\n")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    # Parse once for ownership, dispatch parses again for the normal argparse UX.
    args = build_parser().parse_args()
    read_only = {"status","report","diagnostics","decisions","backup"}
    try:
        with nullcontext() if args.command in read_only else owner_lock(args.db):
            dispatch()
    except (OSError,RuntimeError) as exc:
        raise SystemExit(f"error: {exc}")


if __name__ == "__main__":
    main()
