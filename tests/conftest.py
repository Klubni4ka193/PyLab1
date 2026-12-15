"""Child analyzer processes must test this checkout, not a stale installed wheel."""
import os
from pathlib import Path

SOURCE = str(Path(__file__).resolve().parents[1]/"src")
os.environ["PYTHONPATH"] = SOURCE + (os.pathsep+os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
