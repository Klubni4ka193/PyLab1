"""Comparison is independent of files and persistence."""
from submission_system.features import Features, VERSION
from collections.abc import Iterable
from typing import Any


def jaccard_reference(a: Any, b: Any) -> float | None:
    union = set(a) | set(b)
    return len(set(a) & set(b)) / len(union) if union else None


def jaccard(a: Any, b: Any) -> float | None:
    # Same score without allocating intersection and union sets for every pair.
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    intersection = sum(key in large for key in small)
    union = len(a) + len(b) - intersection
    return intersection / union if union else None


def eligible(a: Features, b: Features) -> bool:
    return (a.submission.submission_id != b.submission.submission_id
            and a.submission.student_id != b.submission.student_id
            and a.submission.assignment_id == b.submission.assignment_id)


def compare(a: Features, b: Features, method: str = "token", threshold: float = 0.5, optimized: bool = True) -> dict[str, Any]:
    if method not in ("token", "ast"):
        raise ValueError("method must be token or ast")
    if a.config_hash != b.config_hash:
        raise ValueError("Feature configurations differ; rebuild the index")
    if not eligible(a, b):
        raise ValueError("Only different students in the same assignment can be compared")
    left = a.tokens if method == "token" else a.ast_nodes
    right = b.tokens if method == "token" else b.ast_nodes
    errors = {"left": a.errors.get(method), "right": b.errors.get(method)}
    score = None if any(errors.values()) else (jaccard if optimized else jaccard_reference)(left, right)
    evidence = []
    if score is not None:
        for key in sorted(left.keys() & right.keys(), key=repr)[:10]:
            evidence.append({"left_lines": left[key][0], "right_lines": right[key][0], "feature": repr(key)})
    return {"left": a.submission.submission_id, "right": b.submission.submission_id,
            "method": method, "analyzer_version": VERSION, "config_hash": a.config_hash,
            "score": score, "status": "insufficient_evidence" if score is None else "ok",
            "review_required": score is not None and score >= threshold,
            "threshold": threshold, "errors": errors, "evidence": evidence,
            "templates": {"left_lines": a.templates, "right_lines": b.templates},
            "explanation": "Сходство требует ручного разбора и не доказывает нарушение."}


def top_k(query: Features, index: Iterable[Features], k: int = 5, method: str = "token", threshold: float = 0.5) -> list[dict[str, Any]]:
    if k < 0:
        raise ValueError("k must be nonnegative")
    candidates = (compare(query, item, method, threshold) for item in index if eligible(query, item))
    import heapq
    return heapq.nlargest(k, candidates, key=lambda x: (x["score"] if x["score"] is not None else -1, x["right"]))
