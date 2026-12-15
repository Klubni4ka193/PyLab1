from copy import deepcopy
from dataclasses import asdict
import json
import pytest
from submission_system.sources import JsonlSubmissionSource, InMemorySubmissionSource
from submission_system.analyzers import LengthAnalyzer, TemplateAnalyzer, BasicContext
from submission_system.plugins import AIDeclarationAnalyzer, BrokenAnalyzer, PermanentError, registry
from submission_system.instrumentation import timed
from submission_system.validation import parse_submission_json, SubmissionInputError
from test_validation_and_import import VALID


@pytest.mark.parametrize("source_type", ["memory","jsonl"])
@pytest.mark.parametrize("analyzer", [LengthAnalyzer,TemplateAnalyzer,AIDeclarationAnalyzer])
def test_source_and_analyzer_contract(tmp_path,source_type,analyzer):
    original = deepcopy(VALID)
    submission = parse_submission_json(json.dumps(original))
    path = tmp_path/"input.jsonl"
    path.write_text(json.dumps(original),encoding="utf-8")
    source = InMemorySubmissionSource([submission]) if source_type=="memory" else JsonlSubmissionSource(path)
    items = source.load()
    report = analyzer().analyze(items[0],BasicContext("lab-1",["print('hello')"]))
    assert report.analyzer_id and report.analyzer_version
    assert isinstance(report.rubric_feedback,list)
    assert items[0] == submission
    assert original == VALID
    for evidence in report.evidence or []:
        assert 1 <= evidence["line"] <= len(getattr(submission,evidence["field"]).splitlines())


@pytest.mark.parametrize("fail", [False,True])
def test_source_closes_on_early_exit_and_error(tmp_path,monkeypatch,fail):
    from pathlib import Path
    path = tmp_path/"input.jsonl"
    path.write_text(json.dumps(VALID)+"\n"+("{bad" if fail else json.dumps(VALID)),encoding="utf-8")
    real_open = Path.open
    opened = []
    def recording(self,*args,**kwargs):
        file = real_open(self,*args,**kwargs)
        opened.append(file)
        return file
    monkeypatch.setattr(Path,"open",recording)
    try:
        with JsonlSubmissionSource(path).open() as source:
            next(source)
            if fail:
                next(source)
    except SubmissionInputError:
        assert fail
    assert opened and all(f.closed for f in opened)


def test_decorator_preserves_metadata_and_records_failure():
    samples = []
    @timed(samples.append)
    def function(value: int) -> int:
        """example"""
        if value<0:
            raise ValueError("bad")
        return value+1
    assert function(1)==2
    with pytest.raises(ValueError):
        function(-1)
    assert len(samples)==2 and all(t>=0 for t in samples)
    assert function.__name__=="function" and function.__doc__=="example"


def test_plugin_failure_is_explicit_and_registry_can_extend():
    from submission_system.analyzer_service import AnalysisService
    reg = registry()
    service = AnalysisService(reg)
    submission = parse_submission_json(json.dumps(VALID))
    with pytest.raises(PermanentError):
        service.analyze("broken",submission,BasicContext("lab-1"))
    assert service.analyze("ai-declaration",submission,BasicContext("lab-1")).score is None


@pytest.mark.parametrize("field,value",[("text",5),("code",None),("student_id",False),("submitted_at","not-a-date")])
def test_runtime_validation_types(field,value):
    with pytest.raises(SubmissionInputError):
        parse_submission_json(json.dumps(dict(VALID,**{field:value})))
