"""Where session records are kept. The application's record of an interview is here, not in a model's context.

Every operation takes the acting user's id. This checks ownership, not who the
user is: the caller must already know that (V3-01).
"""

from threading import Lock
from typing import Protocol

from voice_interviewer.record import SessionRecord, SessionStateError


class SessionNotFoundError(LookupError):
    """There is no such session, or it belongs to someone else. The caller is not told which."""

    def __init__(self) -> None:
        super().__init__("there is no such session for this user")


class SessionConflictError(Exception):
    """The session was changed since it was loaded, or its id is taken. Load it again before changing it."""


class SessionStore(Protocol):
    """Stores must not share objects with callers, and must check and write in one uninterrupted step."""

    def create(self, user_id: str, record: SessionRecord) -> None:
        """Keep a new session that belongs to this user."""

    def load(self, user_id: str, session_id: str) -> SessionRecord:
        """Return the latest version, or raise `SessionNotFoundError`."""

    def save(self, user_id: str, record: SessionRecord) -> None:
        """Replace the previous version with the next one.

        Raises `SessionNotFoundError`, `SessionConflictError` if `record` is not
        based on the latest version, or `SessionStateError` if it changes what
        was already recorded. Nothing is stored then.
        """


class InMemorySessionStore:
    """Keeps sessions as JSON until the process ends."""

    def __init__(self) -> None:
        self._rows: dict[str, tuple[str, str]] = {}  # Session id: owner and record.
        self._lock = Lock()  # Held to check and write only, never during a model call.

    def create(self, user_id: str, record: SessionRecord) -> None:
        record = SessionRecord.model_validate(record)
        if record.owner_id != user_id:
            raise SessionStateError("a session must belong to the acting user")
        if record.version != 1 or record.status != "created":
            raise SessionStateError("only a new session can be created")
        with self._lock:
            if record.session.id in self._rows:
                raise SessionConflictError("the session id is taken")
            self._rows[record.session.id] = (user_id, record.model_dump_json())

    def load(self, user_id: str, session_id: str) -> SessionRecord:
        owner, data = self._rows.get(session_id, (None, ""))
        if owner is None or owner != user_id:
            raise SessionNotFoundError
        return SessionRecord.model_validate_json(data)

    def save(self, user_id: str, record: SessionRecord) -> None:
        with self._lock:
            before = self.load(user_id, record.session.id)
            if record.version != before.version + 1:
                raise SessionConflictError("the session was changed since it was loaded")
            record = SessionRecord.model_validate(record)
            record.check_follows(before)
            self._rows[record.session.id] = (user_id, record.model_dump_json())
