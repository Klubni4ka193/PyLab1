"""Record an end-to-end CLI demo using only synthetic submissions."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def main() -> None:
    steps=[]
    with tempfile.TemporaryDirectory(prefix="lab-demo-") as temporary:
        db=Path(temporary)/"school.sqlite3"
        env=dict(os.environ,PYTHONPATH=str(ROOT/"src"),PYTHONIOENCODING="utf-8")
        def cli(*args,expected=0):
            command=[sys.executable,"-m","submission_system.school_cli","--db",str(db),*args]
            process=subprocess.run(command,capture_output=True,encoding="utf-8",env=env,cwd=temporary,timeout=60)
            if process.returncode!=expected:
                raise RuntimeError(process.stderr+process.stdout)
            result=json.loads(process.stdout)
            steps.append({"command":"school --db demo.sqlite3 "+" ".join(str(a).replace(str(ROOT),"<project>").replace(temporary,"<tmp>") for a in args),"exit_code":process.returncode,"result":result})
            return result
        cli("submit",str(ROOT/"data/submissions.jsonl"))
        job=cli("analyze","sub-001","--key","demo-analysis","--analyzer","template","--config",str(ROOT/"config/default.json"))
        report=cli("report",job["job_id"])
        cli("decide",report["report_id"],"--teacher","teacher-demo","--outcome","needs_clarification","--rationale","Explain the allowed template and AI declaration")
        cli("decide",report["report_id"],"--teacher","teacher-demo","--outcome","no_issue","--rationale","Explanation accepted after manual review")
        cli("decisions",report["report_id"])
        cli("enqueue","sub-001","--key","crash-before")
        cli("run","--crash-at","after_compute",expected=3)
        cli("run")
        cli("enqueue","sub-001","--key","crash-after")
        cli("run","--crash-at","after_commit",expected=3)
        cli("run")
        cli("analyze","sub-001","--key","broken-plugin","--analyzer","broken")
        cli("analyze","sub-001","--key","transient","--config",str(ROOT/"config/transient.json"))
        cli("demo-cancel","sub-001","--key","cancel-example")
        diagnostics=cli("diagnostics")
        cli("backup",str(Path(temporary)/"backup.sqlite3"))
    destination=ROOT/"output/lab4"
    destination.mkdir(parents=True,exist_ok=True)
    (destination/"demo.json").write_text(json.dumps(steps,ensure_ascii=False,indent=2),encoding="utf-8")
    (destination/"diagnostics.json").write_text(json.dumps(diagnostics,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(diagnostics["statuses"],indent=2))


if __name__=="__main__":
    main()
