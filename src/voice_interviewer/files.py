"""Plans, interviews and drafts in one folder on this computer, for the commands in `cli`.

Each item is one JSON file, such as `interview-1.json` with its draft in
`interview-1.draft.json`. This is for one person on
one computer. A store for a service, with recovery and retention, is V3-02.
"""

import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import IO

from pydantic import AwareDatetime, BaseModel, ValidationError

from voice_interviewer.base import DomainModel, Id
from voice_interviewer.draft import Draft
from voice_interviewer.metrics import CaseCall
from voice_interviewer.model.interface import CallMetadata
from voice_interviewer.plan import Approval, ApprovedPlan, InterviewPlan, PlanNotApprovedError
from voice_interviewer.record import SessionRecord, SessionStateError
from voice_interviewer.store import SessionConflictError, SessionNotFoundError


class StorageError(Exception):
    """The folder or a file in it cannot be used. The message is for the user and quotes nothing that was said."""


class PlanFile(DomainModel):
    """A plan, its approval if it has one, and how it was made."""

    plan: InterviewPlan
    approval: Approval | None
    prompt_version: Id
    call: CallMetadata

    def approved(self) -> ApprovedPlan:
        """Raises `PlanNotApprovedError` without an approval of exactly this content."""
        if self.approval is None:
            raise PlanNotApprovedError("nobody has approved this plan")
        try:
            return ApprovedPlan(plan=self.plan, approval=self.approval)
        except ValidationError as error:
            raise PlanNotApprovedError("this plan was changed after it was approved") from error


class InterviewFile(DomainModel):
    saved_at: AwareDatetime
    record: SessionRecord


class DraftFile(DomainModel):
    """The latest draft of an interview, and every call made for one."""

    draft: Draft
    calls: tuple[CaseCall, ...]


class DataFolder:
    """Reads and writes named items. A write replaces the whole file or, if it fails, leaves it as it was."""

    def __init__(self, path: Path):
        self.path = path

    def names(self, kind: str) -> list[str]:
        """The names of this kind, such as `plan-1` and `demo-plan-1` for `plan`, with the oldest number first."""
        found = [re.fullmatch(rf"(demo-)?{kind}-([0-9]+)", file.stem) for file in self.path.glob("*.json")]
        return [match[0] for match in sorted(filter(None, found), key=lambda match: (bool(match[1]), int(match[2])))]

    def next_name(self, kind: str, demo: bool) -> str:
        prefix = f"demo-{kind}-" if demo else f"{kind}-"
        used = [int(name.removeprefix(prefix)) for name in self.names(kind) if name.startswith(prefix)]
        return f"{prefix}{max(used, default=0) + 1}"

    def read[T: DomainModel](self, name: str, kind: type[T]) -> T | None:
        """The item, or None if there is none with this name."""
        path = self._path(name)
        if path is None:
            return None
        try:
            return kind.model_validate_json(path.read_bytes())
        except FileNotFoundError:
            return None
        except OSError as error:
            raise StorageError(f"cannot read {path}: {error.strerror}") from error
        except ValidationError as error:
            # The details can name what the file is about, so only the number is given.
            raise StorageError(
                f"{path} is damaged or was changed ({error.error_count()} problem(s)). It was left as it is."
            ) from None

    def write(self, name: str, item: BaseModel, *, new: bool = False) -> None:
        """Raises `FileExistsError` if `new` and the name is taken."""
        path = self._path(name)
        if path is None:
            raise ValueError(f"{name!r} cannot be a file name")
        data = item.model_dump_json(indent=1).encode()
        type(item).model_validate_json(data)  # What cannot be read again must not replace what can.
        part = path.with_name(f"{path.name}.part")
        try:
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as error:
            raise StorageError(f"cannot write to the folder {self.path}: {error.strerror}") from error
        try:
            if new:
                path.open("xb").close()
            with part.open("wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            _replace(part, path)
        except FileExistsError:
            raise
        except OSError as error:
            if new:
                path.unlink(missing_ok=True)  # It is still empty.
            raise StorageError(f"cannot write {path}: {error.strerror}") from error

    @contextmanager
    def only_here(self, name: str) -> Iterator[None]:
        """Keep other windows away from this item. The system lets go of it if the process dies."""
        try:
            file = self.path.joinpath(f"{name}.lock").open("ab")
        except OSError as error:
            raise StorageError(f"cannot write to {self.path}: {error.strerror}") from error
        with file:
            try:
                _lock(file)
            except OSError:
                raise StorageError(f"{name} is open in another window. Close it there first.") from None
            yield

    def _path(self, name: str) -> Path | None:
        """None for a name that could lead out of the folder."""
        return self.path / f"{name}.json" if re.fullmatch(r"[A-Za-z0-9_-]{1,64}(\.draft)?", name or "") else None


def _replace(part: Path, path: Path) -> None:
    """Replace the file. On Windows a virus scanner or backup can hold it for a moment."""
    for attempt in range(10):
        try:
            return part.replace(path)
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.05 * (attempt + 1))


def _lock(file: IO[bytes]) -> None:
    if os.name == "nt":
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


class FileSessionStore:
    """A `SessionStore` that keeps interviews in a `DataFolder`.

    Threads are kept apart here. A caller that writes from several processes
    must hold `DataFolder.only_here` meanwhile, as the commands do.
    """

    def __init__(self, folder: DataFolder):
        self._folder = folder
        self._lock = Lock()

    def create(self, user_id: str, record: SessionRecord) -> None:
        record = SessionRecord.model_validate(record)
        if record.owner_id != user_id:
            raise SessionStateError("a session must belong to the acting user")
        if record.version != 1 or record.status != "created":
            raise SessionStateError("only a new session can be created")
        with self._lock:
            try:
                self._write(record, new=True)
            except FileExistsError:
                raise SessionConflictError("the session id is taken") from None

    def load(self, user_id: str, session_id: str) -> SessionRecord:
        with self._lock:
            return self._read(user_id, session_id).record

    def saved_at(self, user_id: str, session_id: str) -> datetime:
        """When the session was last saved, which is the last sign of life if its window was closed."""
        with self._lock:
            return self._read(user_id, session_id).saved_at

    def save(self, user_id: str, record: SessionRecord) -> None:
        with self._lock:
            before = self._read(user_id, record.session.id).record
            if record.version != before.version + 1:
                raise SessionConflictError("the session was changed since it was loaded")
            record = SessionRecord.model_validate(record)
            record.check_follows(before)
            self._write(record)

    def _read(self, user_id: str, session_id: str) -> InterviewFile:
        file = self._folder.read(session_id, InterviewFile)
        # The second check is for systems on which `A.json` and `a.json` are the same file.
        if file is None or file.record.owner_id != user_id or file.record.session.id != session_id:
            raise SessionNotFoundError
        return file

    def _write(self, record: SessionRecord, *, new: bool = False) -> None:
        self._folder.write(record.session.id, InterviewFile(saved_at=datetime.now(UTC), record=record), new=new)
