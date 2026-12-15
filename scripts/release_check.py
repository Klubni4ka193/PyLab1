"""Install wheels in a new venv and exercise CLI outside the source directory."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import venv

ROOT=Path(__file__).resolve().parents[1]


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument("--wheel")
    parser.add_argument("--plugin-wheel")
    args=parser.parse_args()
    wheel=Path(args.wheel).resolve() if args.wheel else next((ROOT/"dist").glob("lab_submission_analyzers-*.whl"))
    plugin=Path(args.plugin_wheel).resolve() if args.plugin_wheel else next((ROOT/"dist").glob("lab_example_analyzer-*.whl"))
    transcript=[]
    start=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="lab-release-") as temporary:
        work=Path(temporary)
        environment=work/"venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        python=environment/("Scripts/python.exe" if os.name=="nt" else "bin/python")
        env=dict(os.environ,PYTHONIOENCODING="utf-8")
        env.pop("PYTHONPATH",None)
        def run(*command):
            result=subprocess.run([str(python),*map(str,command)],cwd=work,env=env,capture_output=True,encoding="utf-8",timeout=60)
            transcript.append({"command":[str(c).replace(str(work),"<clean-env>").replace(str(ROOT),"<project>") for c in command],
                               "exit_code":result.returncode,"stdout":result.stdout.replace(str(work),"<clean-env>"),"stderr":result.stderr.replace(str(work),"<clean-env>")})
            if result.returncode:
                raise RuntimeError(result.stdout+result.stderr)
            return result.stdout
        run("-m","pip","install","--no-index","--no-deps",wheel,plugin)
        imported=run("-c","import submission_system, importlib.metadata; print(submission_system.__file__); print(importlib.metadata.version('lab-submission-analyzers'))")
        assert str(ROOT/"src") not in imported and "site-packages" in imported
        submitted=json.loads(run("-m","submission_system.school_cli","submit",ROOT/"data/submissions.jsonl"))
        sid=submitted["accepted"][0]
        job=json.loads(run("-m","submission_system.school_cli","analyze",sid,"--key","external-plugin","--analyzer","nonempty"))
        assert job["status"]=="succeeded"
        report=json.loads(run("-m","submission_system.school_cli","report",job["job_id"]))
        assert report["report"]["analyzer_id"]=="nonempty"
        run("-m","submission_system.school_cli","decide",report["report_id"],"--teacher","release-reviewer","--outcome","no_issue","--rationale","Automated smoke test of manual-decision command")
        assert len(json.loads(run("-m","submission_system.school_cli","decisions",report["report_id"])))==1
    output={"status":"passed","duration_seconds":time.perf_counter()-start,"python":sys.version,
            "wheel":wheel.name,"plugin_wheel":plugin.name,"steps":transcript,
            "reviewer":"automated clean-environment smoke test; independent human review remains pending"}
    destination=ROOT/"output/lab4/release_check.json"
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Clean-environment wheel and external plugin smoke test passed.")


if __name__=="__main__":
    main()
