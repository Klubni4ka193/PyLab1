from dataclasses import replace
from datetime import datetime, timezone
import json
import random
import pytest
from submission_system.models import Submission, AIDeclaration
from submission_system.features import extract, feature_stream, read_validated
from submission_system.comparison import compare, top_k, jaccard, jaccard_reference


def submission(code, sid="a", student=None, assignment="lab-2"):
    return Submission(sid, student or sid, assignment, datetime.now(timezone.utc), "", code, AIDeclaration(False, ""))


CODE = "def total(xs):\n    result = 0\n    for x in xs:\n        result += x\n    return result\n"


@pytest.mark.parametrize("method", ["token", "ast"])
def test_identical_and_formatting(method):
    a = extract(submission(CODE))
    b = extract(submission(CODE.replace(" += ", "  +=  ")+"# comment\n", "b"))
    assert compare(a,b,method)["score"] == 1


def test_rename_and_independent():
    a = extract(submission(CODE))
    b = extract(submission(CODE.replace("xs","items").replace("result","acc").replace(" x "," v ").replace("+= x","+= v"),"b"))
    assert compare(a,b,"ast")["score"] == 1
    c = extract(submission("print('unrelated')\n", "c"))
    assert compare(a,c)["score"] < 0.5


@pytest.mark.parametrize("method", ["token", "ast"])
def test_empty_and_template(method):
    a = extract(submission("print('ready')\n"), ["print('ready')"])
    b = extract(submission("", "b"), ["print('ready')"])
    result = compare(a,b,method)
    assert result["score"] is None
    assert list(result["templates"]["left_lines"]) == [1]
    assert not result["review_required"]


def test_syntax_error_and_tokenization_error():
    a = extract(submission("def broken(:\n pass\n"))
    b = extract(submission(CODE,"b"))
    assert compare(a,b,"ast")["errors"]["left"]
    assert compare(a,b,"ast")["score"] is None
    broken = extract(submission("x = '''", "c"))
    assert compare(broken,b)["score"] is None


def test_topk_filters_versions_self_and_assignments():
    a = extract(submission(CODE))
    index = [a,extract(submission(CODE,"version2","a")),
             extract(submission(CODE,"other",assignment="lab-1")),extract(submission(CODE,"b"))]
    assert [r["right"] for r in top_k(a,index)] == ["b"]
    with pytest.raises(ValueError):
        compare(a,index[1])
    assert top_k(a,index,0) == []


@pytest.mark.parametrize("method", ["token", "ast"])
def test_evidence_has_real_source_ranges(method):
    a,b = extract(submission(CODE)),extract(submission(CODE,"b"))
    result = compare(a,b,method)
    assert result["evidence"]
    for evidence in result["evidence"]:
        for side in ("left_lines", "right_lines"):
            start,end = evidence[side]
            assert 1 <= start <= end <= len(CODE.splitlines())
    assert compare(a,b,method)["score"] == compare(b,a,method)["score"]


def test_optimization_contract_random_sets():
    rng = random.Random(42)
    for _ in range(300):
        a = {rng.randrange(100) for _ in range(rng.randrange(50))}
        b = {rng.randrange(100) for _ in range(rng.randrange(50))}
        assert jaccard(a,b) == jaccard_reference(a,b) == jaccard(b,a)
        assert jaccard(a,b) is None or 0 <= jaccard(a,b) <= 1


def test_lazy_validation(tmp_path):
    path = tmp_path / "input.jsonl"
    row = {"submission_id":"a","student_id":"a","assignment_id":"lab-2","submitted_at":"2026-12-15T00:00:00Z",
           "text":"","code":CODE,"ai_declaration":{"used":False,"details":""}}
    path.write_text(json.dumps(row)+"\n{bad json",encoding="utf-8")
    stream = feature_stream(path)
    assert next(stream).submission.submission_id == "a"
    with pytest.raises(ValueError,match=":2:"):
        next(stream)


def test_corpus_split_and_size():
    from pathlib import Path
    import runpy
    module = runpy.run_path(str(Path(__file__).resolve().parents[1]/"scripts/lab2_experiment.py"))
    data = module["DATA"]
    provenance = json.loads((data/"provenance.json").read_text(encoding="utf-8"))
    pairs = json.loads((data/"pairs.json").read_text(encoding="utf-8"))
    module["check_split"](provenance,pairs)
    assert len(provenance)>=30 and len(pairs)>=40
    assert sum(p["template_only"] for p in pairs)>=5
    assert len(list(read_validated(data/"submissions.jsonl"))) == len(provenance)


def test_template_config_changes_report():
    a,b = submission(CODE),submission(CODE,"b")
    old = compare(extract(a),extract(b))
    new = compare(extract(a,["result += x"]),extract(b,["result += x"]))
    assert old["config_hash"] != new["config_hash"]
    assert list(new["templates"]["left_lines"]) == [4]
    with pytest.raises(ValueError,match="configurations"):
        compare(extract(a),extract(b,["result += x"]))


def test_cache_preserves_scores_evidence_and_identity():
    a,b = submission(CODE),submission(CODE,"b")
    for method in ("token", "ast"):
        cached = compare(extract(a),extract(b),method)
        uncached = compare(extract(a,use_cache=False),extract(b,use_cache=False),method,optimized=False)
        assert json.dumps(cached,sort_keys=True) == json.dumps(uncached,sort_keys=True)
    assert extract(b).submission.student_id == "b"
    with pytest.raises(TypeError):
        extract(a).tokens["mutation"] = []
