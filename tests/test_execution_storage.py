import asyncio
from dataclasses import asdict,replace
import json
import sqlite3
import pytest
from submission_system.analyzers import LengthAnalyzer,BasicContext
from submission_system.execution import JobRunner,QueueFullError,CrashInjected,validate_config
from submission_system.repository import InMemorySubmissionRepository
from submission_system.storage import SQLiteRepository,ConflictError
from submission_system.validation import parse_submission_json
from test_validation_and_import import VALID


def seed(repo):
    submission = parse_submission_json(json.dumps(VALID))
    repo.add(submission)
    return submission


@pytest.mark.parametrize("kind",["memory","sqlite"])
def test_repository_contract(tmp_path,kind):
    repo = InMemorySubmissionRepository() if kind=="memory" else SQLiteRepository(tmp_path/"test.sqlite3")
    try:
        s = parse_submission_json(json.dumps(VALID))
        assert repo.add(s).status=="accepted"
        assert repo.add(s).status=="duplicate"
        assert repo.add(replace(s,code="changed")).status=="conflict"
        assert repo.get(s.submission_id)==s and len(repo)==1
    finally:
        if kind=="sqlite":
            repo.connection.close()


def test_idempotency_rollback_restart_and_decision_history(tmp_path):
    path=tmp_path/"journal.sqlite3"
    with SQLiteRepository(path) as repo:
        s=seed(repo)
        job=repo.create_job(s.submission_id,"length",{},"same-key")
        assert repo.create_job(s.submission_id,"length",{},"same-key")["job_id"]==job["job_id"]
        with pytest.raises(ConflictError):
            repo.create_job(s.submission_id,"template",{},"same-key")
        repo.start(job["job_id"])
        report=asdict(LengthAnalyzer().analyze(s,BasicContext(s.assignment_id)))
        with pytest.raises(sqlite3.OperationalError):
            repo.save_success(job["job_id"],report,fail_commit=True)
        assert repo.job(job["job_id"])["status"]=="running" and repo.report(job["job_id"]) is None
        saved=repo.save_success(job["job_id"],report)
        assert repo.save_success(job["job_id"],report)==saved
        assert repo.decisions(saved["report_id"])==[]
        with pytest.raises(ValueError):
            repo.decide(saved["report_id"],"teacher","policy_violation","")
        repo.decide(saved["report_id"],"teacher-a","needs_clarification","Please explain")
        repo.decide(saved["report_id"],"teacher-b","no_issue","Explanation accepted")
        assert len(repo.decisions(saved["report_id"]))==2
        repo.backup(tmp_path/"backup.sqlite3")
    with SQLiteRepository(path) as repo,SQLiteRepository(tmp_path/"backup.sqlite3") as copy:
        assert repo.report(job["job_id"])==saved==copy.report(job["job_id"])
        assert repo.get(s.submission_id)==s


def test_twenty_jobs_limit_three_with_barrier(tmp_path):
    async def scenario():
        with SQLiteRepository(tmp_path/"jobs.sqlite3") as repo:
            s=seed(repo)
            gate=asyncio.Event()
            three_running=asyncio.Event()
            active=peak=0
            async with JobRunner(repo,3,20) as runner:
                async def invoke(job,config):
                    nonlocal active,peak
                    active+=1
                    peak=max(peak,active)
                    if active==3:
                        three_running.set()
                    await gate.wait()
                    active-=1
                    return {"ok":True,"report":asdict(LengthAnalyzer().analyze(s,BasicContext(s.assignment_id)))}
                runner._invoke=invoke
                for i in range(20):
                    runner.enqueue(s.submission_id,"length",{},str(i))
                await asyncio.wait_for(three_running.wait(),5)
                assert active==3
                gate.set()
                await runner.join()
            assert peak==3
            assert repo.diagnostics()["statuses"]=={"succeeded":20}
    asyncio.run(scenario())


def test_queue_overflow_and_cancel_before_start(tmp_path):
    async def scenario():
        with SQLiteRepository(tmp_path/"jobs.sqlite3") as repo:
            s=seed(repo)
            runner=JobRunner(repo,1,1)
            first=runner.enqueue(s.submission_id,"length",{},"1")
            assert runner.enqueue(s.submission_id,"length",{},"1")==first
            with pytest.raises(QueueFullError):
                runner.enqueue(s.submission_id,"length",{},"2")
            assert repo.get(s.submission_id)==s and len(repo.jobs())==1
            runner.cancel(first["job_id"])
            async with runner:
                await runner.join()
            assert repo.job(first["job_id"])["status"]=="cancelled"
    asyncio.run(scenario())


def test_real_process_cancel_timeout_and_bad_plugin_isolation(tmp_path):
    async def scenario():
        with SQLiteRepository(tmp_path/"jobs.sqlite3") as repo:
            s=seed(repo)
            async with JobRunner(repo,3,10) as runner:
                cancel=runner.enqueue(s.submission_id,"length",{"hang":True,"timeout":30},"cancel")
                timeout=runner.enqueue(s.submission_id,"length",{"hang":True,"timeout":0.05},"timeout")
                bad=runner.enqueue(s.submission_id,"broken",{},"bad")
                good=runner.enqueue(s.submission_id,"length",{},"good")
                await asyncio.wait_for(runner.started[cancel["job_id"]].wait(),5)
                runner.cancel(cancel["job_id"])
                await asyncio.wait_for(runner.join(),20)
                assert not runner.processes
                assert runner.max_active<=3
            assert [repo.job(j["job_id"])["status"] for j in (cancel,timeout,bad,good)]==["cancelled","timed_out","failed","succeeded"]
            assert repo.job(bad["job_id"])["attempt_no"]==1
            assert repo.connection.execute("SELECT count(*) FROM decisions").fetchone()[0]==0
    asyncio.run(scenario())


def test_transient_retries_exhaustion_and_secret_free_logs(tmp_path):
    async def scenario():
        with SQLiteRepository(tmp_path/"jobs.sqlite3") as repo:
            s=seed(repo)
            sleeps=[]
            async def no_wait(delay):
                sleeps.append(delay)
            log=tmp_path/"logs.jsonl"
            async with JobRunner(repo,1,10,log,seed=42,sleeper=no_wait) as runner:
                success=runner.enqueue(s.submission_id,"length",{"fail_until":2,"max_attempts":3,"backoff":0.1,"jitter":0.01},"retry-success")
                failure=runner.enqueue(s.submission_id,"length",{"fail_until":10,"max_attempts":2},"retry-failure")
                await asyncio.wait_for(runner.join(),20)
            assert repo.job(success["job_id"])["status"]=="succeeded"
            assert repo.job(success["job_id"])["attempt_no"]==3
            assert repo.job(failure["job_id"])["status"]=="failed"
            assert repo.job(failure["job_id"])["attempt_no"]==2
            assert len(sleeps)==3 and 0.1<=sleeps[0]<=0.11 and 0.2<=sleeps[1]<=0.21
            events=[json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            assert len(events)==5
            assert all(set(e)=={"correlation_id","job_id","attempt_no","status","duration_ms","error_code","analyzer_version"} for e in events)
            assert s.code not in log.read_text(encoding="utf-8")
    asyncio.run(scenario())


@pytest.mark.parametrize("point",["after_compute","after_commit"])
def test_crash_in_both_windows_and_recovery(tmp_path,point):
    path=tmp_path/"jobs.sqlite3"
    async def crash():
        with SQLiteRepository(path) as repo:
            s=seed(repo)
            job=repo.create_job(s.submission_id,"length",{},"crash")
            with pytest.raises(CrashInjected):
                await JobRunner(repo).execute(job["job_id"],point)
            assert not JobRunner(repo).processes
            assert repo.job(job["job_id"])["status"]==("running" if point=="after_compute" else "succeeded")
            return job["job_id"]
    job_id=asyncio.run(crash())
    async def recover():
        with SQLiteRepository(path) as repo:
            async with JobRunner(repo) as runner:
                await runner.resume()
                await runner.join()
            assert repo.job(job_id)["status"]=="succeeded"
            assert repo.connection.execute("SELECT count(*) FROM reports WHERE job_id=?",(job_id,)).fetchone()[0]==1
            attempts=repo.connection.execute("SELECT status FROM attempts WHERE job_id=? ORDER BY attempt_no",(job_id,)).fetchall()
            assert [r[0] for r in attempts]==(["interrupted","succeeded"] if point=="after_compute" else ["succeeded"])
    asyncio.run(recover())


def test_database_unavailable_and_invalid_configuration(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        SQLiteRepository(tmp_path/"missing"/"database.sqlite3")
    for config in ({"timeout":0},{"max_attempts":0},{"jitter":-1},{"unknown":True}):
        with pytest.raises(ValueError):
            validate_config(config)


def test_real_twenty_process_jobs_and_untrusted_code_is_not_executed(tmp_path):
    async def scenario():
        marker=tmp_path/"must-not-exist.txt"
        with SQLiteRepository(tmp_path/"journal.sqlite3") as repo:
            s=seed(repo)
            dangerous=replace(s,submission_id="untrusted",code=f"open({str(marker)!r}, 'w').write('executed')")
            repo.add(dangerous)
            async with JobRunner(repo,3,20) as runner:
                for i in range(20):
                    runner.enqueue(dangerous.submission_id,"length",{},f"real-{i}")
                await asyncio.wait_for(runner.join(),30)
                assert runner.max_active==3 and not runner.processes
            assert repo.diagnostics()["statuses"]=={"succeeded":20}
            assert not marker.exists()
    asyncio.run(scenario())
