"""An explicit single scheduler owner; status/report readers need no lock."""
from contextlib import contextmanager
import os
from pathlib import Path
from collections.abc import Iterator


@contextmanager
def owner_lock(database: str) -> Iterator[None]:
    lock_path = Path(database).with_suffix(Path(database).suffix+".owner")
    with lock_path.open("a+b") as stream:
        if stream.tell()==0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("another CLI owns this database; wait for its completion") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name=="nt":
                msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
