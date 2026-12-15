"""Copy only deliverable files to a clean destination; never delete existing data."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]
SKIP={".git",".venv",".release-check",".idea",".pytest_cache","__pycache__","tmp","logs","build","dist","release"}


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument("destination")
    args=parser.parse_args()
    destination=Path(args.destination).resolve()
    if destination.exists():
        raise SystemExit("Use a new empty destination; existing files will not be overwritten")
    if destination==ROOT or ROOT in destination.parents:
        raise SystemExit("Choose a destination outside the source checkout")
    destination.mkdir(parents=True)
    copied=[]
    for path in ROOT.rglob("*"):
        relative=path.relative_to(ROOT)
        if not path.is_file() or any(part in SKIP or part.endswith(".egg-info") for part in relative.parts):
            continue
        if path.suffix in {".pyc",".sqlite3"} or ".sqlite3" in path.name:
            continue
        target=destination/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,target)
        copied.append(str(relative).replace("\\","/"))
    for wheel in (ROOT/"dist").glob("*.whl"):
        target=destination/"dist"/wheel.name
        target.parent.mkdir(exist_ok=True)
        shutil.copy2(wheel,target)
    manifest={str(path.relative_to(destination)).replace("\\","/"):hashlib.sha256(path.read_bytes()).hexdigest()
              for path in destination.rglob("*") if path.is_file()}
    (destination/"SHA256SUMS.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Prepared {len(copied)} source/artifact files in {destination}")


if __name__=="__main__":
    main()
