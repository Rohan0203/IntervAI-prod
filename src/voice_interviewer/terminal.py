"""Hold a text interview in a terminal.

Every answer is stored before the model is asked, so whatever happens then, it
is kept. The candidate can leave at every prompt, without a model call.
"""

import os
import sys
import textwrap
import time

from voice_interviewer.conduct import close_session, keep_answer, resume_session, skip_answer, take_step
from voice_interviewer.demo import LABEL
from voice_interviewer.model.interface import (
    ContentFilterError,
    InvalidOutputError,
    ModelAuthenticationError,
    ModelError,
    ModelProviderError,
    ModelRateLimitError,
    ModelRefusalError,
    ModelTimeoutError,
    TextModel,
    TruncatedOutputError,
)
from voice_interviewer.planning import one_line
from voice_interviewer.record import SessionRecord
from voice_interviewer.session import Turn
from voice_interviewer.store import SessionStore

STOP, SKIP = "/stop", "/skip"

HOW_TO_ANSWER = (
    "Write as many lines as you like. An empty line sends your answer.",
    f"{STOP} ends the interview, at every prompt. Ctrl+C leaves it, so that you can go on later.",
    "To leave a question, just say so. You can also correct or withdraw what you said before.",
)

_ADVICE = {
    ModelAuthenticationError: "The provider refused the key, or the key may not use this deployment. Set the key again.",
    ModelTimeoutError: "The model did not answer in time. Trying again often helps.",
    ModelRateLimitError: "The provider is limiting requests. Wait a minute before you try again.",
    ModelProviderError: "The provider could not be reached or gave an error. Check the network, the address and the deployment name.",
    ModelRefusalError: "The model declined to reply.",
    ContentFilterError: "The provider's content filter blocked this. Trying again rarely helps.",
    TruncatedOutputError: "The model's reply was cut off. A higher VOICE_INTERVIEWER_MODEL_MAX_COMPLETION_TOKENS can help.",
    InvalidOutputError: "The model's reply could not be used. Trying again can help.",
}


def explain(error: ModelError) -> str:
    """What went wrong and what to do. The error's own text has no key, prompt or answer in it."""
    advice = _ADVICE.get(type(error), "The model could not be used.")
    return f"{advice}\n  Details: {type(error).__name__}: {one_line(str(error))}"


class _Leaving(Exception):
    """The candidate leaves. `unsent` is what they had written but not sent."""

    def __init__(self, how: str, unsent: str = ""):
        self.how, self.unsent = how, unsent


def wants_to_start(prompt: str) -> bool:
    """Wait for Enter. False if the candidate would rather not."""
    while True:
        try:
            typed = input(prompt).strip().casefold()
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        if typed in ("", STOP):
            return not typed
        print(f"Press Enter, or write {STOP}.")


def hold_interview(store: SessionStore, model: TextModel, user_id: str, session_id: str, *, demo: bool) -> SessionRecord:
    """Go on with the interview from where it is until it ends or the candidate leaves. Returns the ended record."""
    who = {"user_id": user_id, "session_id": session_id}
    speaker = f"INTERVIEWER [{LABEL}]" if demo else "INTERVIEWER"
    try:
        while not (record := store.load(user_id, session_id)).ended:
            waiting = record.waiting()
            request_id = waiting.request_id if waiting else f"r{len(record.steps) + 1}"
            if waiting:
                turn = record.turn(waiting.answer_turn)
                answer = turn.text if turn else None
            elif record.session.turns:
                _say(speaker, record.session.turns[-1])
                answer = _read_answer()
            else:
                answer = None
            if not demo:
                print("\n(Waiting for the model. This can take a minute.)")
            try:
                take_step(store, model, **who, request_id=request_id, answer=answer)
            except ModelError as error:
                if _after_failure(error, answered=answer is not None) == SKIP:
                    skip_answer(store, user_id, session_id)
        _say(speaker, record.session.turns[-1])
        return record
    except _Leaving as leaving:
        if leaving.unsent:
            record = store.load(user_id, session_id)
            keep_answer(store, user_id, session_id, f"r{len(record.steps) + 1}", leaving.unsent)
            print("What you had written was kept, but the interviewer has not read it.")
        return close_session(store, user_id, session_id, leaving.how)
    except KeyboardInterrupt:  # While the model was working.
        print()
        record = store.load(user_id, session_id)
        return record if record.ended else close_session(store, user_id, session_id, "abandoned")


def reopen(store: SessionStore, user_id: str, session_id: str, cut_off_at: object) -> None:
    """Make an interview that was left or cut off ready to go on.

    One that was cut off, such as by closing the window, has no end in its
    record. It gets the time of the last save, so the time away does not count.
    """
    if not store.load(user_id, session_id).ended:
        close_session(store, user_id, session_id, "abandoned", clock=lambda: cut_off_at)
    resume_session(store, user_id, session_id)


def _say(speaker: str, turn: Turn) -> None:
    print(f"\n{speaker}:")
    for line in turn.text.splitlines():
        print(textwrap.fill(one_line(line), 100, initial_indent="  ", subsequent_indent="  "))


def _read_answer() -> str:
    """The candidate's answer, which can have several lines. Raises `_Leaving` with what was written so far."""
    print(f"\nYour answer. An empty line sends it, and {STOP} ends the interview.")
    lines: list[str] = []
    while True:
        try:
            line = input("  (Enter sends it) > " if lines else "> ")
        except (EOFError, KeyboardInterrupt):
            print()
            raise _Leaving("abandoned", _text(lines)) from None
        command = line.strip().casefold()
        if command == STOP:
            raise _Leaving("candidate_stopped", _text(lines))
        if command == SKIP and not lines:
            print(f"{SKIP} works only after an answer could not be read. To leave a question, just say so.")
        elif command or (lines and _more_was_pasted()):
            lines.append(line)
        elif lines:
            return _text(lines)
        else:
            print(f"Nothing was sent, because there is no answer yet. Write one, or {STOP}.")


def _text(lines: list[str]) -> str:
    """The lines as one text that can be stored. A character that is only half there is replaced."""
    return "\n".join(lines).strip().encode("utf-8", "replace").decode()


def _more_was_pasted() -> bool:
    """Whether more text is already waiting, so that an empty line in a pasted text does not send half of it."""
    if os.name != "nt" or not sys.stdin.isatty():
        return False
    import msvcrt

    time.sleep(0.05)
    return msvcrt.kbhit()


def _after_failure(error: ModelError, *, answered: bool) -> str:
    """Tell the candidate and ask what to do. Returns `/skip`, or nothing to try again."""
    print(f"\nTHE INTERVIEWER COULD NOT REPLY. {explain(error)}")
    if answered:
        print("  Your answer is saved.")
    if isinstance(error, ModelAuthenticationError):
        raise _Leaving("failed")  # The key is read at the start, so trying again here cannot help.
    choices = ["Enter tries again."]
    if answered:
        choices.append(f"{SKIP} goes on without this answer. It is kept and marked as not read, not as a poor answer.")
    print("  " + "\n  ".join([*choices, f"{STOP} ends the interview."]))
    while True:
        try:
            typed = input("> ").strip().casefold()
        except (EOFError, KeyboardInterrupt):
            print()
            raise _Leaving("abandoned") from None
        if typed == STOP:
            raise _Leaving("candidate_stopped")
        if not typed or (typed == SKIP and answered):
            return typed
        print(f"Your last answer still waits. Press Enter, or write {f'{SKIP} or ' if answered else ''}{STOP}.")
