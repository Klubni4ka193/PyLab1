"""Lazy validated input and source-located token/AST features (Python Core)."""
import ast
import hashlib
import io
import json
import tokenize
import keyword
from dataclasses import dataclass, replace
from functools import lru_cache
from datetime import datetime, timezone
from types import MappingProxyType
from pathlib import Path
from collections.abc import Iterator
from collections.abc import Iterable

from submission_system.models import Submission, AIDeclaration
from submission_system.validation import parse_submission_json, SubmissionInputError

VERSION = "2.0"


@dataclass
class Features:
    submission: Submission
    tokens: dict
    ast_nodes: dict
    templates: list[int]
    errors: dict[str, str]
    config_hash: str


def read_validated(path: str | Path) -> Iterator[Submission]:
    """Fail with the physical line number; never read the whole input at once."""
    with Path(path).open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                try:
                    yield parse_submission_json(line)
                except SubmissionInputError as exc:
                    raise ValueError(f"{path}:{number}: {exc.error.field}: {exc}") from exc


class NormalizeNames(ast.NodeTransformer):
    def __init__(self, source: str):
        self.names = {}
        # Lexical source order, including decorators/defaults/comprehensions.
        # Keywords are syntax, not identifiers; string literals stay unchanged.
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.NAME and not keyword.iskeyword(token.string):
                self.canonical(token.string)

    def canonical(self, name):
        if name not in self.names:
            self.names[name] = f"id{len(self.names)}"
        return self.names[name]

    def visit(self, node):
        # Node locations survive normalization; fields are visited deterministically.
        for field in ("id", "arg", "name", "attr", "asname"):
            value = getattr(node, field, None)
            if isinstance(value, str):
                setattr(node, field, self.canonical(value))
        for field in ("names",):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                node.names = [self.canonical(name) for name in node.names]
        return super().visit(node)


def _extract(submission: Submission, templates: Iterable[str] = ()) -> Features:
    allowed = set(templates)
    lines = submission.code.splitlines(keepends=True)
    excluded = [i for i, line in enumerate(lines, 1) if line.strip() in allowed]
    # Keep line positions and indentation; pass keeps an otherwise empty suite valid.
    cleaned = "".join((" " * (len(line)-len(line.lstrip())) + "pass\n")
                      if i in excluded else line for i, line in enumerate(lines, 1))
    config_hash = hashlib.sha256(json.dumps([VERSION, sorted(allowed)], ensure_ascii=False).encode()).hexdigest()
    result = Features(submission, {}, {}, excluded, {}, config_hash)
    ignored = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
               tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING}
    try:
        ts = [t for t in tokenize.generate_tokens(io.StringIO(cleaned).readline)
              if t.type not in ignored and t.start[0] not in excluded
              and not (t.type == tokenize.ERRORTOKEN and t.string.isspace())]
        if any(t.type == tokenize.ERRORTOKEN for t in ts):
            raise ValueError("Invalid token in source")
        for i in range(len(ts)-2):
            group = ts[i:i+3]
            key = tuple((t.type, t.string) for t in group)
            result.tokens.setdefault(key, []).append((group[0].start[0], group[-1].end[0]))
    except (tokenize.TokenError, IndentationError, ValueError, SyntaxError) as exc:
        result.errors["token"] = str(exc)
    try:
        tree = ast.parse(cleaned)
        tree = NormalizeNames(cleaned).visit(tree)
        # Located subtrees retain operators, constants and statement structure.
        for node in ast.walk(tree):
            if hasattr(node, "lineno") and node.lineno not in excluded:
                key = ast.dump(node, include_attributes=False)
                result.ast_nodes.setdefault(key, []).append((node.lineno, node.end_lineno))
    except (SyntaxError, ValueError) as exc:
        result.errors["ast"] = str(exc)
    return result


@lru_cache(maxsize=128)
def _cached_code(code, templates, version):
    dummy = Submission("", "", "", datetime(2000,1,1,tzinfo=timezone.utc), "", code, AIDeclaration(False,""))
    result = _extract(dummy, templates)
    result.tokens = MappingProxyType({k: tuple(v) for k,v in result.tokens.items()})
    result.ast_nodes = MappingProxyType({k: tuple(v) for k,v in result.ast_nodes.items()})
    result.errors = MappingProxyType(result.errors)
    result.templates = tuple(result.templates)
    return result


def extract(submission: Submission, templates: Iterable[str] = (), use_cache: bool = True) -> Features:
    if not use_cache:
        return _extract(submission, templates)
    cached = _cached_code(submission.code, tuple(sorted(set(templates))), VERSION)
    return replace(cached, submission=submission)


def feature_stream(path: str | Path, templates: Iterable[str] = (), use_cache: bool = True) -> Iterator[Features]:
    for submission in read_validated(path):
        yield extract(submission, templates, use_cache)
