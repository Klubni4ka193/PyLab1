import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from submission_system.models import Submission
from submission_system.validation import parse_submission_json


class SubmissionSource(Protocol):
    def load(self) -> list[Submission]:
        """Возвращает набор корректных сдач."""


class InMemorySubmissionSource:
    def __init__(self, submissions: list[Submission]) -> None:
        self._submissions = list(submissions)

    def load(self) -> list[Submission]:
        return list(self._submissions)


class JsonlSubmissionSource:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    @contextmanager
    def open(self) -> Iterator[Iterator[Submission]]:
        """The caller owns a context, including early exit and parse failure."""
        with self.path.open("r", encoding="utf-8") as file:
            yield (parse_submission_json(line) for line in file if line.strip())

    def load(self) -> list[Submission]:
        with self.open() as submissions:
            return list(submissions)
