from dataclasses import asdict
import json
import pytest
from submission_system.worker import validate_report
from submission_system.analyzers import LengthAnalyzer,BasicContext
from submission_system.plugins import PermanentError
from submission_system.validation import parse_submission_json
from test_validation_and_import import VALID


@pytest.mark.parametrize("patch",[
    {"similarity":2},{"score":float("nan")},{"rubric_feedback":"invalid"},
    {"evidence":[{"field":"code","line":200}]},
    {"evidence":[{"field":"code","line":1,"matched_text":"fabricated"}]},
])
def test_invalid_report_is_rejected(patch):
    s=parse_submission_json(json.dumps(VALID))
    report=asdict(LengthAnalyzer().analyze(s,BasicContext(s.assignment_id)))
    with pytest.raises(PermanentError):
        validate_report(dict(report,**patch),s)
