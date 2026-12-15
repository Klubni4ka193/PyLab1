"""Private subprocess adapter. It parses but never executes submitted Python."""
from dataclasses import asdict
import json
import sys
import time
from threading import Event

from submission_system.analyzers import BasicContext
from submission_system.plugins import registry, PermanentError, TransientError
from submission_system.validation import parse_submission_json


def validate_report(report: dict, submission) -> None:
    required = {"analyzer_id", "analyzer_version", "rubric_feedback", "score", "similarity", "evidence"}
    if set(report) != required or not isinstance(report["rubric_feedback"],list):
        raise PermanentError("invalid report schema")
    if not all(isinstance(s,str) for s in report["rubric_feedback"]):
        raise PermanentError("invalid feedback")
    for field in ("score", "similarity"):
        value = report[field]
        if value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not 0 <= value <= 1):
            raise PermanentError("invalid score")
    if not isinstance(report["analyzer_id"], str) or not report["analyzer_id"] or not isinstance(report["analyzer_version"], str):
        raise PermanentError("invalid analyzer metadata")
    for evidence in report["evidence"] or []:
        field, line = evidence.get("field"), evidence.get("line")
        if field not in {"text","code"} or not isinstance(line,int) or not 1 <= line <= len(getattr(submission,field).splitlines()):
            raise PermanentError("invalid evidence reference")
        if "matched_text" in evidence and evidence["matched_text"] != getattr(submission,field).splitlines()[line-1]:
            raise PermanentError("unconfirmed evidence")


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        request = json.load(sys.stdin)
        config = request["config"]
        submission = parse_submission_json(json.dumps(request["submission"]))
        if config.get("hang"):
            Event().wait()
        time.sleep(config.get("delay", 0))
        if config.get("permanent_error"):
            raise PermanentError("configured permanent error")
        if request["attempt_no"] <= config.get("fail_until", 0):
            raise TransientError("dependency unavailable")
        analyzer = registry().create(request["analyzer_id"])
        context = BasicContext(submission.assignment_id, config.get("allowed_templates",[]))
        context.reference_submission = parse_submission_json(json.dumps(request["reference"])) if request.get("reference") else None
        report = asdict(analyzer.analyze(submission, context))
        validate_report(report, submission)
        if report["analyzer_id"] != request["analyzer_id"]:
            raise PermanentError("wrong analyzer id")
        result = {"ok":True,"report":report}
    except TransientError:
        result = {"ok":False,"error_code":"dependency_unavailable","transient":True}
    except Exception:
        # Exception messages may contain source code or provider secrets.
        result = {"ok":False,"error_code":"permanent_adapter_error","transient":False}
    print(json.dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    main()
