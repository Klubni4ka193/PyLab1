import json
import os
from pathlib import Path
import subprocess
import sys


def cli(db,*args,expected=0):
    process=subprocess.run([sys.executable,"-m","submission_system.school_cli","--db",str(db),*args],capture_output=True,encoding="utf-8",timeout=30)
    assert process.returncode==expected,(process.stdout,process.stderr)
    return json.loads(process.stdout) if process.stdout else None


def test_cli_across_processes_crash_recovery_and_teacher(tmp_path):
    root=Path(__file__).resolve().parents[1]
    db=tmp_path/"school.sqlite3"
    imported=cli(db,"submit",str(root/"data/submissions.jsonl"))
    sid=imported["accepted"][0]
    job=cli(db,"enqueue",sid,"--key","demo")
    cli(db,"run","--crash-at","after_compute",expected=3)
    assert cli(db,"status",job["job_id"])["status"]=="running"
    cli(db,"run")
    report=cli(db,"report",job["job_id"])
    assert report["report"]["analyzer_id"]=="length"
    cli(db,"decide",report["report_id"],"--teacher","teacher-1","--outcome","no_issue","--rationale","Reviewed manually")
    assert len(cli(db,"decisions",report["report_id"]))==1
    backup=tmp_path/"backup.sqlite3"
    cli(db,"backup",str(backup))
    restored=tmp_path/"restored.sqlite3"
    cli(restored,"restore",str(backup))
    assert cli(restored,"report",job["job_id"])==report


def test_single_owner_lock(tmp_path):
    from submission_system.ownership import owner_lock
    import pytest
    db=str(tmp_path/"school.sqlite3")
    with owner_lock(db):
        with pytest.raises(RuntimeError,match="another CLI"):
            with owner_lock(db):
                pass
