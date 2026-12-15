"""SQLite journal: immutable submissions, jobs, attempts, canonical reports, decisions."""
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator
from uuid import uuid4

from submission_system.models import Submission
from submission_system.repository import StoreResult, submission_hash
from submission_system.validation import parse_submission_json

TERMINAL = {"succeeded", "failed", "timed_out", "cancelled"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def config_hash(value: dict) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def submission_json(submission: Submission) -> str:
    data = asdict(submission)
    data["submitted_at"] = submission.submitted_at.isoformat()
    return canonical(data)


class ConflictError(ValueError):
    pass


class SQLiteRepository:
    def __init__(self, path: str | Path = "school.sqlite3") -> None:
        self.path = str(path)
        self.connection = sqlite3.connect(self.path, timeout=5)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript('''
        CREATE TABLE IF NOT EXISTS submissions (
            submission_id TEXT PRIMARY KEY, digest TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs (
            job_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
            submission_id TEXT NOT NULL REFERENCES submissions, submission_hash TEXT NOT NULL,
            analyzer_id TEXT NOT NULL, config_hash TEXT NOT NULL, config TEXT NOT NULL,
            correlation_id TEXT NOT NULL, status TEXT NOT NULL, attempt_no INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, error_code TEXT);
        CREATE TABLE IF NOT EXISTS attempts (
            job_id TEXT NOT NULL REFERENCES jobs, attempt_no INTEGER NOT NULL,
            status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, error_code TEXT,
            PRIMARY KEY(job_id,attempt_no));
        CREATE TABLE IF NOT EXISTS reports (
            report_id TEXT PRIMARY KEY, job_id TEXT NOT NULL UNIQUE REFERENCES jobs,
            payload TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS decisions (
            decision_id TEXT PRIMARY KEY, report_id TEXT NOT NULL REFERENCES reports,
            teacher_id TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN
            ('no_issue','needs_clarification','policy_violation')), rationale TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK(outcome != 'policy_violation' OR length(trim(rationale)) > 0));
        PRAGMA user_version=1;
        ''')

    def __enter__(self) -> "SQLiteRepository":
        return self

    def __exit__(self, *args: Any) -> None:
        self.connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connection:
            yield self.connection

    def add(self, submission: Submission) -> StoreResult:
        digest = submission_hash(submission)
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO submissions VALUES(?,?,?)",
                       (submission.submission_id, digest, submission_json(submission)))
        row = self.connection.execute("SELECT * FROM submissions WHERE submission_id=?", (submission.submission_id,)).fetchone()
        if row["digest"] != digest:
            return StoreResult("conflict", parse_submission_json(row["payload"]))
        # changes() refers to the last INSERT on this connection.
        accepted = self.connection.execute("SELECT changes()").fetchone()[0]
        return StoreResult("accepted" if accepted else "duplicate", parse_submission_json(row["payload"]))

    def get(self, submission_id: str) -> Submission | None:
        row = self.connection.execute("SELECT payload FROM submissions WHERE submission_id=?", (submission_id,)).fetchone()
        return parse_submission_json(row[0]) if row else None

    def __len__(self) -> int:
        return self.connection.execute("SELECT count(*) FROM submissions").fetchone()[0]

    def by_key(self, key: str) -> dict | None:
        row = self.connection.execute("SELECT * FROM jobs WHERE idempotency_key=?", (key,)).fetchone()
        return dict(row) if row else None

    def create_job(self, submission_id: str, analyzer_id: str, config: dict, key: str) -> dict:
        if not key.strip():
            raise ValueError("idempotency_key must not be empty")
        submission = self.get(submission_id)
        if submission is None:
            raise KeyError(submission_id)
        digest, chash = submission_hash(submission), config_hash(config)
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO jobs(job_id,idempotency_key,submission_id,submission_hash,analyzer_id,config_hash,config,correlation_id,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (uuid4().hex, key, submission_id, digest, analyzer_id, chash, canonical(config), uuid4().hex, "queued", now()))
            job = self.by_key(key)
            if (job["submission_hash"], job["analyzer_id"], job["config_hash"]) != (digest, analyzer_id, chash):
                raise ConflictError("idempotency_key reused with different payload")
        return job

    def job(self, job_id: str) -> dict:
        row = self.connection.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return dict(row)

    def jobs(self) -> list[dict]:
        return [dict(row) for row in self.connection.execute("SELECT * FROM jobs ORDER BY created_at,job_id")]

    def start(self, job_id: str) -> dict:
        with self.transaction() as db:
            job = self.job(job_id)
            if job["status"] != "queued":
                raise ConflictError("job is not queued")
            attempt = job["attempt_no"] + 1
            timestamp = now()
            db.execute("UPDATE jobs SET status='running',attempt_no=?,started_at=?,finished_at=NULL,error_code=NULL WHERE job_id=?", (attempt,timestamp,job_id))
            db.execute("INSERT INTO attempts VALUES(?,?, 'running',?,NULL,NULL)", (job_id,attempt,timestamp))
        return self.job(job_id)

    def finish(self, job_id: str, status: str, code: str | None = None) -> None:
        if status not in (TERMINAL - {"succeeded"}) | {"queued"}:
            raise ValueError(status)
        with self.transaction() as db:
            job = self.job(job_id)
            if job["status"] in TERMINAL:
                return
            timestamp = now()
            db.execute("UPDATE attempts SET status=?,error_code=?,finished_at=? WHERE job_id=? AND attempt_no=? AND status='running'",
                       ("retry" if status == "queued" else status,code,timestamp,job_id,job["attempt_no"]))
            db.execute("UPDATE jobs SET status=?,error_code=?,finished_at=? WHERE job_id=?", (status,code,None if status=="queued" else timestamp,job_id))

    def save_success(self, job_id: str, report: dict, fail_commit: bool = False) -> dict:
        with self.transaction() as db:
            job = self.job(job_id)
            existing = self.report(job_id)
            if existing:
                if canonical(existing["report"]) != canonical(report):
                    raise ConflictError("canonical report already differs")
                return existing
            if job["status"] != "running":
                raise ConflictError("job is not running")
            db.execute("INSERT INTO reports VALUES(?,?,?,?)", (uuid4().hex,job_id,canonical(report),now()))
            if fail_commit:
                raise sqlite3.OperationalError("injected commit failure")
            db.execute("UPDATE jobs SET status='succeeded',finished_at=?,error_code=NULL WHERE job_id=?", (now(),job_id))
            db.execute("UPDATE attempts SET status='succeeded',finished_at=? WHERE job_id=? AND attempt_no=?", (now(),job_id,job["attempt_no"]))
        return self.report(job_id)

    def report(self, job_id: str) -> dict | None:
        row = self.connection.execute("SELECT * FROM reports WHERE job_id=?", (job_id,)).fetchone()
        return {"report_id":row["report_id"],"job_id":row["job_id"],"report":json.loads(row["payload"])} if row else None

    def recover(self) -> list[str]:
        """Single CLI owner: interrupted attempts retained, then explicitly requeued."""
        with self.transaction() as db:
            for job in self.jobs():
                if job["status"] == "running":
                    db.execute("UPDATE attempts SET status='interrupted',finished_at=?,error_code='process_interrupted' WHERE job_id=? AND attempt_no=?", (now(),job["job_id"],job["attempt_no"]))
                    db.execute("UPDATE jobs SET status='queued',error_code='process_interrupted' WHERE job_id=?", (job["job_id"],))
        return [j["job_id"] for j in self.jobs() if j["status"] == "queued"]

    def decide(self, report_id: str, teacher_id: str, outcome: str, rationale: str) -> str:
        if not teacher_id.strip() or outcome not in {"no_issue","needs_clarification","policy_violation"}:
            raise ValueError("invalid human decision")
        if outcome == "policy_violation" and not rationale.strip():
            raise ValueError("policy_violation requires a human rationale")
        decision_id = uuid4().hex
        with self.transaction() as db:
            db.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?)", (decision_id,report_id,teacher_id,outcome,rationale,now()))
        return decision_id

    def decisions(self, report_id: str) -> list[dict]:
        return [dict(r) for r in self.connection.execute("SELECT * FROM decisions WHERE report_id=? ORDER BY created_at", (report_id,))]

    def diagnostics(self) -> dict:
        statuses = {row[0]:row[1] for row in self.connection.execute("SELECT status,count(*) FROM jobs GROUP BY status")}
        retries = self.connection.execute("SELECT coalesce(sum(max(attempt_no-1,0)),0) FROM jobs").fetchone()[0]
        duration = self.connection.execute("SELECT coalesce(sum((julianday(finished_at)-julianday(started_at))*86400000),0) FROM attempts WHERE finished_at IS NOT NULL").fetchone()[0]
        return {"statuses":statuses,"retries":retries,"attempt_duration_ms":round(duration,3),
                "jobs":self.jobs(),"attempts":[dict(r) for r in self.connection.execute("SELECT * FROM attempts ORDER BY started_at")]}

    def backup(self, path: str | Path) -> None:
        if Path(path).resolve() == Path(self.path).resolve():
            raise ValueError("backup target must differ from the database")
        with sqlite3.connect(path) as target:
            self.connection.backup(target)
