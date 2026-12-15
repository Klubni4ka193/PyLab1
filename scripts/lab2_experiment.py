"""Reproducible synthetic corpus, held-out evaluation and sequential profiling."""
import argparse
import cProfile
from dataclasses import replace
import io
import json
from pathlib import Path
import platform
import pstats
import random
import statistics
import sys
import time
import tracemalloc
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from submission_system.features import extract, feature_stream, VERSION, _cached_code
from submission_system.comparison import compare, jaccard, jaccard_reference, eligible

DATA = ROOT / "data/lab2"
OUT = ROOT / "output/lab2"
SEED = 42


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def generate():
    DATA.mkdir(parents=True, exist_ok=True)
    records, provenance, pairs = [], [], []
    for family in range(8):
        split = "tune" if family < 4 else "evaluation"
        base = f"def solve(values):\n    result = {family}\n    for value in values:\n        result += value * {family+2}\n    return result\n"
        renamed = base.replace("values", "items").replace("result", "total").replace("value", "item")
        # A known derivative with an added guard tests structural drift on held-out families.
        if family >= 4:
            renamed = renamed.replace("    return total", "    if not items:\n        return 0\n    return total")
        independent = f"def solve(values):\n    return sum(values) * {family+2} + {family}\n"
        codes = [base, base, base.replace(" += ", "  +=  ") + "# formatting variant\n", renamed,
                 independent,
                 "# approved header\nprint('ready')\n", "", "def broken(:\n    pass\n"]
        kinds = ["original", "exact_copy", "formatting", "rename", "independent_sum_formula", "template_only", "empty", "syntax_error"]
        for variant, (kind, code) in enumerate(zip(kinds, codes)):
            sid = f"f{family}-{variant}"
            records.append({"submission_id": sid, "student_id": f"student-{family}-{variant}",
                            "assignment_id": "lab-2", "submitted_at": "2026-12-15T12:00:00+03:00",
                            "text": "Учебный синтетический пример.", "code": code,
                            "ai_declaration": {"used": True, "details": "Синтетический корпус подготовлен с помощью Codex."}})
            provenance.append({"submission_id": sid, "family_id": f"family-{family}", "assignment_id": "lab-2",
                               "split": split, "kind": kind,
                               "parent": f"f{family}-0" if variant in (1, 2, 3) else None,
                               "origin": "AI-assisted synthetic example; no real student data",
                               "transformation": kind + (" with added empty-input guard" if variant == 3 and family >= 4 else "")})
        for variant in range(1, 8):
            pairs.append({"left": f"f{family}-0", "right": f"f{family}-{variant}", "split": split,
                          "derivation_relation": variant in (1, 2, 3), "template_only": False})
        # Shared approved boilerplate between independently authored synthetic families.
        neighbor = (family // 4)*4 + (family+1) % 4
        pairs.append({"left": f"f{family}-5", "right": f"f{neighbor}-5", "split": split,
                      "derivation_relation": False, "template_only": True})
    (DATA / "submissions.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False)+"\n" for x in records), encoding="utf-8")
    write_json(DATA / "provenance.json", provenance)
    write_json(DATA / "pairs.json", pairs)
    write_json(DATA / "config.json", {"analyzer_version": VERSION, "allowed_templates": ["# approved header", "print('ready')"], "seed": SEED})


def check_split(provenance, pairs):
    meta = {r["submission_id"]: r for r in provenance}
    family_sets = {}
    for split in ("tune", "evaluation"):
        family_sets[split] = {r["family_id"] for r in provenance if r["split"] == split}
    assert not family_sets["tune"] & family_sets["evaluation"]
    seen = set()
    for p in pairs:
        assert p["left"] != p["right"]
        key = tuple(sorted((p["left"], p["right"])))
        assert key not in seen
        seen.add(key)
        assert all(meta[p[side]]["split"] == p["split"] for side in ("left", "right"))
        assert meta[p["left"]]["assignment_id"] == meta[p["right"]]["assignment_id"]
    return family_sets


def metrics(rows, threshold):
    tp = fp = tn = fn = unknown = 0
    for row in rows:
        positive = row["derivation_relation"]
        score = row["result"]["score"]
        unknown += score is None
        predicted = score is not None and score >= threshold
        tp += positive and predicted
        fp += not positive and predicted
        tn += not positive and not predicted
        fn += positive and not predicted
    precision = tp/(tp+fp) if tp+fp else 0
    recall = tp/(tp+fn) if tp+fn else 0
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": precision, "recall": recall,
            "f1": 2*precision*recall/(precision+recall) if precision+recall else 0,
            "undefined": unknown, "undefined_rate": unknown/len(rows), "n": len(rows)}


def evaluate():
    config = json.loads((DATA / "config.json").read_text(encoding="utf-8"))
    pairs = json.loads((DATA / "pairs.json").read_text(encoding="utf-8"))
    provenance = json.loads((DATA / "provenance.json").read_text(encoding="utf-8"))
    groups = check_split(provenance, pairs)
    index = {x.submission.submission_id: x for x in feature_stream(DATA / "submissions.jsonl", config["allowed_templates"])}
    summary, all_rows = {}, []
    for method in ("token", "ast"):
        rows = [dict(p, result=compare(index[p["left"]], index[p["right"]], method)) for p in pairs]
        tune = [x for x in rows if x["split"] == "tune"]
        thresholds = sorted({0., 1., 1.000001} | {r["result"]["score"] for r in tune if r["result"]["score"] is not None})
        threshold = max(thresholds, key=lambda t: (metrics(tune, t)["f1"], t))
        for row in rows:
            row["result"]["threshold"] = threshold
            row["result"]["review_required"] = row["result"]["score"] is not None and row["result"]["score"] >= threshold
        summary[method] = {"threshold": threshold, "tune": metrics(tune, threshold),
                           "evaluation": metrics([x for x in rows if x["split"] == "evaluation"], threshold)}
        all_rows.extend(rows)
    write_json(OUT / "quality.json", {"seed": SEED, "version": VERSION, "config": config,
              "families": {k: sorted(v) for k,v in groups.items()}, "methods": summary,
              "undefined_policy": "No review signal; counted as negative in confusion matrix and separately reported as undefined"})
    write_json(OUT / "pairs.json", all_rows)
    return list(index.values()), summary


def benchmark(index, load_directory):
    rng = random.Random(SEED)
    measurements = []
    profile = cProfile.Profile()
    for size in (100, 1000, 5000):
        path = load_directory / f"load-{size}.jsonl"
        with path.open("w", encoding="utf-8") as stream:
            for i in range(size):
                # Load corpus: correct nonempty functions only; unique students.
                code = index[rng.randrange(4)*8].submission.code
                row = {"submission_id": f"load-{i}", "student_id": f"load-student-{i}", "assignment_id": "lab-2",
                       "submitted_at": "2026-12-15T12:00:00+03:00", "text": "", "code": code,
                       "ai_declaration": {"used": True, "details": "Synthetic load"}}
                stream.write(json.dumps(row)+"\n")
        for optimized in (False, True):
            for repeat in range(3):
                _cached_code.cache_clear()
                tracemalloc.start()
                start = time.perf_counter()
                features = list(feature_stream(path, use_cache=optimized))
                query = features[0]
                score_fn = jaccard if optimized else jaccard_reference
                checksum = 0
                for candidate in features[1:]:
                    for method in ("tokens", "ast_nodes"):
                        checksum += score_fn(getattr(query, method), getattr(candidate, method)) or 0
                elapsed = time.perf_counter()-start
                _, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                measurements.append({"n": size, "optimized": optimized, "repeat": repeat,
                    "wall_seconds": elapsed, "peak_bytes": peak, "comparisons": 2*(size-1), "checksum": checksum})
                del features
        path.unlink()
    # Separate cProfile run: profiling overhead does not pollute timed repetitions.
    profile.enable()
    for i in range(1000):
        extract(index[(i % 4)*8].submission,use_cache=False)
    profile.disable()
    output = io.StringIO()
    pstats.Stats(profile, stream=output).strip_dirs().sort_stats("cumulative").print_stats(25)
    (OUT / "profile.txt").write_text(output.getvalue(), encoding="utf-8")
    medians = []
    for size in (100,1000,5000):
        for optimized in (False,True):
            rows = [r for r in measurements if r["n"] == size and r["optimized"] == optimized]
            medians.append({"n":size, "optimized":optimized, "wall_seconds":statistics.median(r["wall_seconds"] for r in rows),
                            "peak_bytes":statistics.median(r["peak_bytes"] for r in rows)})
    # Isolate repeated pair comparison to expose the allocation optimization.
    micro = []
    for optimized in (False,True):
        samples = []
        fn = jaccard if optimized else jaccard_reference
        for _ in range(3):
            start = time.perf_counter()
            for i in range(20000):
                fn(index[0].tokens, index[1].tokens)
            samples.append(time.perf_counter()-start)
        micro.append({"optimized":optimized,"repeats":samples,"median_seconds":statistics.median(samples),"pairs":20000})
    write_json(OUT / "performance.json", {"seed":SEED,"python":sys.version,"platform":platform.platform(),
              "processor":platform.processor(),"scope":"Sequential read/validate/token+AST index plus one query per method; tracemalloc active; no concurrency",
              "runs":measurements,"medians":medians,"comparison_microbenchmark":micro})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-benchmark", action="store_true")
    args = parser.parse_args()
    generate()
    OUT.mkdir(parents=True, exist_ok=True)
    index, summary = evaluate()
    if not args.skip_benchmark:
        with tempfile.TemporaryDirectory(prefix="lab2-load-") as temporary:
            benchmark(index,Path(temporary))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
