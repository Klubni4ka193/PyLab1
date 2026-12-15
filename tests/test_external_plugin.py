import importlib.util
from pathlib import Path
from dataclasses import asdict
import json
from types import SimpleNamespace
from submission_system import plugins
from submission_system.analyzers import BasicContext
from submission_system.validation import parse_submission_json
from submission_system.worker import validate_report
from test_validation_and_import import VALID


def test_new_entrypoint_plugin_obeys_contract(monkeypatch):
    path=Path(__file__).resolve().parents[1]/"examples/extra_analyzer/example_analyzer.py"
    spec=importlib.util.spec_from_file_location("example_analyzer",path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(plugins,"entry_points",lambda **kwargs:[SimpleNamespace(name="nonempty",load=lambda:module.NonemptyAnalyzer)])
    analyzer=plugins.registry().create("nonempty")
    s=parse_submission_json(json.dumps(VALID))
    report=asdict(analyzer.analyze(s,BasicContext(s.assignment_id)))
    validate_report(report,s)
    assert report["analyzer_id"]=="nonempty" and report["score"] is None
