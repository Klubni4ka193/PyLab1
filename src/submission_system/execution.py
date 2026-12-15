"""Bounded asyncio scheduler with separately terminable analyzer processes."""
import asyncio
import json
from pathlib import Path
import random
import sys
import time
from typing import Any

from submission_system.storage import SQLiteRepository, TERMINAL, canonical, config_hash, submission_json
from submission_system.repository import submission_hash


class QueueFullError(RuntimeError):
    pass


class CrashInjected(RuntimeError):
    """Test hook: preserves the same journal state as a lost parent process."""


def validate_config(config: dict) -> None:
    allowed = {"allowed_templates","timeout","max_attempts","backoff","jitter","delay","hang","fail_until","permanent_error","reference_submission_id"}
    if set(config)-allowed:
        raise ValueError("unknown analyzer configuration")
    import math
    for key in ("timeout","backoff","jitter","delay"):
        value = config.get(key, 10 if key=="timeout" else 0)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0 or (key=="timeout" and value==0):
            raise ValueError(f"invalid {key}")
    for key,default in (("max_attempts",3),("fail_until",0)):
        value = config.get(key,default)
        if type(value) is not int or value < (1 if key=="max_attempts" else 0) or value>100:
            raise ValueError(f"invalid {key}")
    if not isinstance(config.get("allowed_templates",[]),list) or not all(isinstance(s,str) for s in config.get("allowed_templates",[])):
        raise ValueError("invalid templates")
    if any(type(config[k]) is not bool for k in ("hang","permanent_error") if k in config):
        raise ValueError("invalid fault simulation flag")


class JobRunner:
    def __init__(self, repository: SQLiteRepository, concurrency_limit: int = 3, queue_limit: int = 20,
                 log_path: str | Path | None = None, seed: int = 42, sleeper=asyncio.sleep) -> None:
        if concurrency_limit < 1 or queue_limit < 1:
            raise ValueError("limits must be positive")
        self.repo = repository
        self.concurrency_limit = concurrency_limit
        self.queue = asyncio.Queue(maxsize=queue_limit)
        self.workers: list[asyncio.Task] = []
        self.active: dict[str,asyncio.Task] = {}
        self.processes: dict[str,asyncio.subprocess.Process] = {}
        self.started: dict[str,asyncio.Event] = {}
        self.max_active = 0
        self.log_path = Path(log_path) if log_path else None
        self.rng = random.Random(seed)
        self.sleeper = sleeper

    async def __aenter__(self) -> "JobRunner":
        self.workers = [asyncio.create_task(self._loop()) for _ in range(self.concurrency_limit)]
        return self

    async def __aexit__(self, exc_type: Any, *args: Any) -> None:
        try:
            if exc_type is None:
                await self.join()
        finally:
            for worker in self.workers:
                worker.cancel()
            await asyncio.gather(*self.workers,return_exceptions=True)
            # execute() always kills and reaps its child in a finally clause.
            assert not self.processes

    def enqueue(self, submission_id: str, analyzer_id: str, config: dict, key: str) -> dict:
        validate_config(config)
        existing = self.repo.by_key(key)
        if existing:
            # Repository performs full hash/config conflict checking.
            return self.repo.create_job(submission_id,analyzer_id,config,key)
        if self.queue.full():
            raise QueueFullError("queue_limit reached; submission is preserved")
        job = self.repo.create_job(submission_id,analyzer_id,config,key)
        self.started[job["job_id"]] = asyncio.Event()
        self.queue.put_nowait(job["job_id"])
        return job

    async def resume(self) -> None:
        # Backpressure when durable backlog exceeds the in-memory queue limit.
        for job_id in self.repo.recover():
            self.started[job_id] = asyncio.Event()
            await self.queue.put(job_id)

    async def join(self) -> None:
        await self.queue.join()

    def cancel(self, job_id: str) -> None:
        job = self.repo.job(job_id)
        if job["status"] in TERMINAL:
            return
        task = self.active.get(job_id)
        if task:
            task.cancel()
        else:
            self.repo.finish(job_id,"cancelled","cancelled_before_start")
            self._log(self.repo.job(job_id),0,"cancelled_before_start")

    async def _loop(self) -> None:
        while True:
            job_id = await self.queue.get()
            try:
                if self.repo.job(job_id)["status"] in TERMINAL:
                    continue
                task = asyncio.create_task(self.execute(job_id))
                self.active[job_id] = task
                try:
                    await task
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise
                except Exception:
                    # Preserve a running journal for explicit recovery if storage itself fails.
                    self._log(self.repo.job(job_id),0,"storage_or_scheduler_error")
            finally:
                self.active.pop(job_id,None)
                self.queue.task_done()

    async def _invoke(self, job: dict, config: dict) -> dict:
        request = {"submission":json.loads(submission_json(self.repo.get(job["submission_id"]))),
                   "analyzer_id":job["analyzer_id"],"attempt_no":job["attempt_no"],"config":config}
        if config.get("reference_submission_id"):
            reference = self.repo.get(config["reference_submission_id"])
            if reference is None:
                return {"ok":False,"error_code":"missing_reference","transient":False}
            request["reference"] = json.loads(submission_json(reference))
        spawning = asyncio.create_task(asyncio.create_subprocess_exec(sys.executable,"-m","submission_system.worker",
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE))
        try:
            process = await asyncio.shield(spawning)
        except asyncio.CancelledError:
            # Cancellation during OS process creation must not lose ownership.
            process = await spawning
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise
        self.processes[job["job_id"]] = process
        self.max_active = max(self.max_active,len(self.processes))
        self.started.setdefault(job["job_id"],asyncio.Event()).set()
        try:
            output,_ = await asyncio.wait_for(process.communicate(canonical(request).encode("utf-8")), config.get("timeout",10))
            if process.returncode:
                return {"ok":False,"error_code":"worker_unavailable","transient":True}
            try:
                response = json.loads(output.decode("utf-8"))
                if not isinstance(response,dict) or type(response.get("ok")) is not bool:
                    raise ValueError("invalid worker envelope")
                return response
            except (ValueError,UnicodeDecodeError):
                return {"ok":False,"error_code":"invalid_worker_response","transient":False}
        finally:
            if process.returncode is None:
                process.kill()
            await process.wait()
            self.processes.pop(job["job_id"],None)

    async def execute(self, job_id: str, crash_at: str | None = None) -> None:
        job = self.repo.job(job_id)
        config = json.loads(job["config"])
        validate_config(config)
        max_attempts = config.get("max_attempts",3)
        try:
            while self.repo.job(job_id)["attempt_no"] < max_attempts:
                job = self.repo.start(job_id)
                start = time.perf_counter()
                try:
                    result = await self._invoke(job,config)
                except TimeoutError:
                    self.repo.finish(job_id,"timed_out","timeout")
                    self._log(self.repo.job(job_id),(time.perf_counter()-start)*1000,"timeout")
                    return
                except OSError:
                    result = {"ok":False,"error_code":"worker_unavailable","transient":True}
                if result["ok"]:
                    if crash_at == "after_compute":
                        raise CrashInjected(crash_at)
                    self.repo.save_success(job_id,result["report"])
                    if crash_at == "after_commit":
                        raise CrashInjected(crash_at)
                    self._log(self.repo.job(job_id),(time.perf_counter()-start)*1000,None,result["report"]["analyzer_version"])
                    return
                transient = result.get("transient",False)
                retry = transient and job["attempt_no"] < max_attempts
                self.repo.finish(job_id,"queued" if retry else "failed",result["error_code"])
                self._log(self.repo.job(job_id),(time.perf_counter()-start)*1000,result["error_code"])
                if not retry:
                    return
                delay = config.get("backoff",0.05)*2**(job["attempt_no"]-1) + self.rng.uniform(0,config.get("jitter",0.01))
                await self.sleeper(min(delay,60))
            self.repo.finish(job_id,"failed","attempts_exhausted_during_recovery")
        except asyncio.CancelledError:
            self.repo.finish(job_id,"cancelled","cancelled_during_execution")
            self._log(self.repo.job(job_id),0,"cancelled_during_execution")
            raise

    def _log(self, job: dict, duration: float, code: str | None, version: str = "unknown") -> None:
        if self.log_path:
            self.log_path.parent.mkdir(parents=True,exist_ok=True)
            event = {"correlation_id":job["correlation_id"],"job_id":job["job_id"],"attempt_no":job["attempt_no"],
                     "status":job["status"],"duration_ms":round(duration,3),"error_code":code,
                     "analyzer_version":version}
            with self.log_path.open("a",encoding="utf-8") as stream:
                stream.write(canonical(event)+"\n")
