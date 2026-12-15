"""Save the actual test command and output for the reports."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def main() -> None:
    process=subprocess.run([sys.executable,"-m","pytest","-q"],cwd=ROOT,capture_output=True,encoding="utf-8",env=dict(os.environ,PYTHONIOENCODING="utf-8"),timeout=120)
    output={"command":"python -m pytest -q","exit_code":process.returncode,"stdout":process.stdout,"stderr":process.stderr,"python":sys.version,"platform":platform.platform()}
    destination=ROOT/"output/verification.json"
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf-8")
    print(process.stdout)
    if process.returncode:
        raise SystemExit(process.returncode)


if __name__=="__main__":
    main()
