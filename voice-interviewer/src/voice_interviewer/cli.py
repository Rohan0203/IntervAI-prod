"""Try the application in a terminal, with the scripted demo or with the configured model.

    python -m voice_interviewer check                     check the settings, without calling the model
    python -m voice_interviewer plan JOB_FILE [--demo]    prepare a plan from a job description
    python -m voice_interviewer approve PLAN              read a plan and approve it
    python -m voice_interviewer interview PLAN            hold an interview
    python -m voice_interviewer resume INTERVIEW          go on with an interview that was left
    python -m voice_interviewer report INTERVIEW          show the draft and the metrics
    python -m voice_interviewer list                      show what is stored

`--demo` is given once, for the plan. All that follows from a demo plan is a demo
too, and says so. Exit code: 0 done, 1 not done, such as a failed call or a plan
that was not approved, 2 the command cannot be used like this.
"""

import argparse
import os
import sys
import traceback
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from voice_interviewer.base import MODES
from voice_interviewer.config import ConfigError, ModelSettings, load_model_settings, load_settings
from voice_interviewer.conduct import create_session
from voice_interviewer.demo import LABEL, DemoModel
from voice_interviewer.draft import ENDINGS, NoAnalysis, prepare_draft, render_draft
from voice_interviewer.files import DataFolder, DraftFile, FileSessionStore, PlanFile, StorageError
from voice_interviewer.interviewer import Limits
from voice_interviewer.metrics import CaseCall, describe_calls, summarize_calls
from voice_interviewer.model.interface import InvalidOutputError, ModelError, TextModel, create_model
from voice_interviewer.plan import PlanNotApprovedError
from voice_interviewer.planning import one_line, prepare_plan, render_plan
from voice_interviewer.record import SessionRecord
from voice_interviewer.store import SessionConflictError, SessionNotFoundError
from voice_interviewer.terminal import HOW_TO_ANSWER, STOP, explain, hold_interview, reopen, wants_to_start

PROGRAM = "python -m voice_interviewer"
USER = "local-user"  # One person uses these commands on their own computer. This is not a sign-in.
DEMO_JOB = "docs/demo-job.txt"
_LINE = "=" * 78
_DEMO_NOTICE = (
    f"{_LINE}\n{LABEL}. Every reply comes from a script. No AI model is used and nothing is sent.\n"
    f"This says nothing about how well a real model would do.\n{_LINE}"
)


class CommandError(Exception):
    """The command cannot do this. The message tells the user why and what to do."""


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Redirected output on Windows cannot hold every character.
        stream.reconfigure(errors="backslashreplace")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    try:
        folder = DataFolder(load_settings(os.environ).data_folder)
        return args.run(folder, args)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 1
    except (CommandError, ConfigError, StorageError) as error:
        print(f"error: {error}", file=sys.stderr)
    except Exception as error:
        # A traceback could show what was said, so only the place is given.
        place = traceback.extract_tb(error.__traceback__)[-1]
        print(
            f"error: unexpected {type(error).__name__} at {Path(place.filename).name}, line {place.lineno}. "
            "This is a defect, so please report this line. What was saved before is kept.",
            file=sys.stderr,
        )
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Try the AI interviewer in a terminal.")
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    def command(name: str, run: object, text: str) -> argparse.ArgumentParser:
        added = commands.add_parser(name, help=text, description=text)
        added.set_defaults(run=run)
        return added

    command("check", _check, "check the settings, without calling the model")
    plan = command("plan", _plan, "prepare an interview plan from a job description")
    plan.add_argument("job_file", type=Path, help="a plain text file")
    plan.add_argument("--demo", action="store_true", help=f"use scripted replies, which fit {DEMO_JOB} only")
    plan.add_argument("--mode", choices=MODES, default=MODES[0], help="what the interview is for (default: %(default)s)")
    command("approve", _approve, "read a plan and approve it").add_argument("plan", help="such as plan-1")
    command("interview", _interview, "hold an interview from an approved plan").add_argument("plan", help="such as plan-1")
    for name, run, text in (
        ("resume", _resume, "go on with an interview that was left"),
        ("report", _report, "show the draft report and the metrics of an interview"),
    ):
        command(name, run, text).add_argument("interview", help="such as interview-1")
    command("list", _list, "show the stored plans and interviews")
    return parser


def _check(folder: DataFolder, args: argparse.Namespace) -> int:
    print(f"Plans, interviews and drafts are stored in: {folder.path}")
    try:
        settings = load_model_settings(os.environ)
        create_model(settings)
    except ConfigError as error:
        raise ConfigError(
            f"no model can be used yet: {error}\n"
            f"The scripted demo needs no settings. Start it with: {PROGRAM} plan {DEMO_JOB} --demo"
        ) from error
    print(f"Model: {_destination(settings)}")
    print("API key: set, and not shown here")
    print(f"Limit for one call: {settings.timeout_seconds:g} seconds, {settings.max_retries} retries")
    print("The settings are complete. No model was called, so this does not show that the key and address work.")
    print("To test them with one short call: python -m voice_interviewer.model.smoke")
    return 0


def _plan(folder: DataFolder, args: argparse.Namespace) -> int:
    job_text = _read_job(args.job_file)
    model = _model(args.demo)
    if not args.demo:
        print(f"Sending the job text to {_destination(load_model_settings(os.environ))}. This can take a minute.")
    try:
        proposal = prepare_plan(job_text, args.mode, model)
    except InvalidOutputError as error:
        if args.demo:
            raise CommandError(f"the scripted demo works with {DEMO_JOB} only; use that file, unchanged") from error
        return _call_failed("No plan was made.", error)
    except ModelError as error:
        return _call_failed("No plan was made.", error)

    name = folder.next_name("plan", args.demo)
    plan = proposal.plan.model_copy(update={"id": name})
    folder.write(name, PlanFile(plan=plan, approval=None, prompt_version=proposal.prompt_version, call=proposal.call), new=True)
    _show_labelled(render_plan(plan), args.demo)
    call = CaseCall(stage="plan", prompt_version=proposal.prompt_version, error=None, metadata=proposal.call)
    print("\n" + "\n".join(["METRICS OF THIS PLAN", *_metrics([call], args.demo)]))
    print(f"\nSaved as {name}. It cannot be used until a person approves it.")
    print(f"Next: {PROGRAM} approve {name}")
    return 0


def _approve(folder: DataFolder, args: argparse.Namespace) -> int:
    name = args.plan
    stored = _find_plan(folder, name)
    demo = _is_demo(name)
    _show_labelled(render_plan(stored.plan), demo)
    print()
    try:
        approval = stored.approved().approval
        print(f"{name} is already approved, by {one_line(approval.approved_by)} on {approval.approved_at:%Y-%m-%d %H:%M} UTC.")
        print(f"Next: {PROGRAM} interview {name}")
        return 0
    except PlanNotApprovedError as error:
        print(f"{name} is not approved: {error}.")
    print("Read all of it, and CHECK THESE FIRST with most care. Your name is stored with your approval.")
    try:
        person = input("Your name, or only Enter to leave it unapproved: ").strip()
        agreed = bool(person) and input(f'To approve exactly this plan as "{one_line(person)}", write approve: ')
    except EOFError:
        print()
        agreed = ""
    if not agreed or agreed.strip().casefold() != "approve":
        print(f"{name} was NOT approved. To change it, edit the job text and prepare a new plan.")
        return 1
    # What is stored is the plan that was shown, even if the file was changed meanwhile.
    approved = stored.plan.approve(approved_by=person.encode("utf-8", "replace").decode(), approved_at=datetime.now(UTC))
    folder.write(name, stored.model_copy(update={"approval": approved.approval}))
    print(f"{name} was approved by {one_line(approved.approval.approved_by)}.")
    print(f"Next: {PROGRAM} interview {name}")
    return 0


def _interview(folder: DataFolder, args: argparse.Namespace) -> int:
    try:
        approved = _find_plan(folder, args.plan).approved()
    except PlanNotApprovedError as error:
        raise CommandError(f"{args.plan} cannot be used: {error}. Run: {PROGRAM} approve {args.plan}") from error
    demo, limits = _is_demo(args.plan), Limits()
    model = _model(demo)
    _introduce(folder, limits, demo)
    if not wants_to_start(f"Press Enter to start, or write {STOP} to leave: "):
        print("The interview was not started, and nothing was stored.")
        return 1
    store = FileSessionStore(folder)
    while True:
        name = folder.next_name("interview", demo)
        try:
            create_session(store, USER, approved, limits=limits, session_id=name)
            break
        except SessionConflictError:  # Another window took the name.
            continue
    with folder.only_here(name):
        return _hold(store, model, name, demo)


def _resume(folder: DataFolder, args: argparse.Namespace) -> int:
    name, store = args.interview, FileSessionStore(folder)
    _find_interview(folder, store, name)
    with folder.only_here(name):
        record = _find_interview(folder, store, name)  # Again, because another window may just have closed it.
        if record.end_reason not in (None, "candidate_stopped"):
            raise CommandError(f"{name} is over: {ENDINGS[record.end_reason]}. Run: {PROGRAM} report {name}")
        demo = _is_demo(name)
        model = _model(demo)
        _introduce(folder, record.limits, demo)
        minutes = record.progress(record.history[-1].at if record.ended else store.saved_at(USER, name)).elapsed_seconds / 60
        print(f"{name} goes on after {minutes:.0f} minute(s). The time since then does not count.")
        if waiting := record.waiting():
            print("Your last answer has no reply yet, so it is sent first." if waiting.answer_turn else "It has no question yet.")
        if not wants_to_start(f"Press Enter to go on, or write {STOP} to leave: "):
            print("Nothing was changed.")
            return 1
        reopen(store, USER, name, store.saved_at(USER, name))
        return _hold(store, model, name, demo)


def _hold(store: FileSessionStore, model: TextModel, name: str, demo: bool) -> int:
    print(f"\nThis interview is saved as {name} after every step.")
    record = hold_interview(store, model, USER, name, demo=demo)
    print(f"\n{_LINE}\n{f'{LABEL}. ' if demo else ''}{name} has stopped: {ENDINGS[record.end_reason or record.status]}.")
    if unread := record.unread_answers():
        print(f"Answers that were kept but not read by the interviewer: {len(unread)}")
    if record.end_reason in (None, "candidate_stopped"):
        print(f"To go on later: {PROGRAM} resume {name}")
    print(f"For the draft and metrics: {PROGRAM} report {name}")
    return 0 if record.status == "finished" else 1


def _report(folder: DataFolder, args: argparse.Namespace) -> int:
    name, store = args.interview, FileSessionStore(folder)
    _find_interview(folder, store, name)
    with folder.only_here(name):
        record = _find_interview(folder, store, name)
        if not record.ended:
            raise CommandError(
                f"{name} has not ended, for example because its window was closed. "
                f"Run: {PROGRAM} resume {name}. You can end it there with {STOP}."
            )
        demo = _is_demo(name)
        stored = folder.read(f"{name}.draft", DraftFile)
        missing = stored and stored.draft.record_version == record.version and stored.draft.analysis
        # An interview that went on needs a new draft, and a failed summary is tried again.
        if not missing or (isinstance(missing, NoAnalysis) and missing.error):
            model = _model(demo)
            if not demo:
                print(f"Asking {_destination(load_model_settings(os.environ))} for a summary, once. This can take a minute.")
            stored = _new_draft(record, model, stored)
            folder.write(f"{name}.draft", stored)

    draft = stored.draft
    _show_labelled(render_draft(draft), demo)
    unread = len(record.unread_answers())
    print("\nMETRICS OF THIS INTERVIEW")
    print(f"answers: {len(draft.answers)}, of which {unread} not read by the interviewer")
    print(f"interview time: {record.progress(record.history[-1].at).elapsed_seconds / 60:.1f} minutes")
    print("limits it was started with:\n  " + "\n  ".join(record.limits.describe()))
    print("the interview:\n  " + "\n  ".join(_metrics(record.calls, demo)))
    print("this draft, with earlier tries:\n  " + "\n  ".join(_metrics(stored.calls, demo)))
    print("\nA person must review this draft. It gives no score and no hiring recommendation.")
    if isinstance(draft.analysis, NoAnalysis) and draft.analysis.error:
        print(f"The summary could not be made ({draft.analysis.error}). To try again: {PROGRAM} report {name}")
        return 1
    return 0


def _new_draft(record: SessionRecord, model: TextModel, before: DraftFile | None) -> DraftFile:
    draft = prepare_draft(record, model)
    calls = before.calls if before else ()
    if draft.call:
        error = draft.analysis.error if isinstance(draft.analysis, NoAnalysis) else None
        calls += (CaseCall(stage="draft", prompt_version=draft.prompt_version, error=error, metadata=draft.call),)
    return DraftFile(draft=draft, calls=calls)


def _list(folder: DataFolder, args: argparse.Namespace) -> int:
    print(f"Stored in {folder.path}")
    store, damaged = FileSessionStore(folder), False
    for kind in ("plan", "interview"):
        names = folder.names(kind)
        print(f"\n{kind.upper()}S: {len(names)}")
        for name in names:
            try:
                state = _plan_state(_find_plan(folder, name)) if kind == "plan" else _interview_state(store.load(USER, name))
            except (StorageError, SessionNotFoundError):
                state, damaged = "DAMAGED, cannot be read", True
            print(f"- {name}{f' [{LABEL}]' if _is_demo(name) else ''}: {state}")
    return 2 if damaged else 0


def _plan_state(stored: PlanFile) -> str:
    try:
        state = f"approved by {one_line(stored.approved().approval.approved_by)}"
    except PlanNotApprovedError as error:
        state = f"not approved, {error}"
    return f"{one_line(stored.plan.role)}; {state}"


def _interview_state(record: SessionRecord) -> str:
    plan = record.session.approved_plan.plan
    answers = sum(turn.speaker == "candidate" for turn in record.session.turns)
    state = ENDINGS[record.end_reason or record.status] if record.ended else "not ended, can be resumed"
    return f"from {plan.id}; {answers} answer(s); {state}"


def _read_job(path: Path) -> str:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise CommandError(f"there is no file {path}. Check the name, and the folder you are in: {Path.cwd()}") from None
    except OSError as error:
        raise CommandError(f"cannot read {path}: {error.strerror}. It must be a text file.") from error
    try:
        # Windows PowerShell writes UTF-16 with this mark.
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise CommandError(f"{path} is not plain text. Copy the job description into a .txt file, saved as UTF-8.")
    if not text.strip():
        raise CommandError(f"{path} is empty")
    return text.replace("\r\n", "\n")


def _find_plan(folder: DataFolder, name: str) -> PlanFile:
    stored = folder.read(name, PlanFile) if name in folder.names("plan") else None
    if stored is None:
        raise CommandError(f"there is no plan {one_line(name)}. To see what there is: {PROGRAM} list")
    if stored.plan.id != name:  # A copied demo file must not pass for a real plan.
        raise StorageError(f"the file of {name} holds another plan, {stored.plan.id}. It was left as it is.")
    return stored


def _find_interview(folder: DataFolder, store: FileSessionStore, name: str) -> SessionRecord:
    try:
        if name in folder.names("interview"):
            return store.load(USER, name)
    except SessionNotFoundError:
        pass
    raise CommandError(f"there is no interview {one_line(name)}. To see what there is: {PROGRAM} list")


def _is_demo(name: str) -> bool:
    """The name is part of what is approved and of the record, so a demo stays a demo."""
    return name.startswith("demo-")


def _model(demo: bool) -> TextModel:
    return DemoModel() if demo else create_model(load_model_settings(os.environ))


def _destination(settings: ModelSettings) -> str:
    host = urlsplit(settings.base_url).netloc
    where = f"a test server on this computer ({host})" if settings.is_loopback else f"{settings.provider} at {host}"
    return f"{where}, deployment {one_line(settings.deployment)}"


def _introduce(folder: DataFolder, limits: Limits, demo: bool) -> None:
    """Tell the candidate what this is and where their words go, before anything is stored or sent."""
    if demo:
        print(_DEMO_NOTICE)
        sent = "It is not sent anywhere, because this is a scripted demo."
    else:
        sent = f"With each answer, the conversation is also sent to {_destination(load_model_settings(os.environ))}."
    lines = [
        "You will talk to an AI interviewer, not to a person." + (" In this demo it follows a script." if demo else ""),
        f"What you write is stored as text on this computer, in {folder.path}.",
        sent,
        "A person must review the result. The AI gives no score and no hiring recommendation.",
        "Use invented details only. Do not write about real people, clients or employers.",
    ]
    print("\n".join(["\nBEFORE YOU START", *(f"- {line}" for line in lines)]))
    print("\n".join(["\nLIMITS", *(f"- {line}" for line in limits.describe())]))
    print("\n".join(["\nHOW TO ANSWER", *(f"- {line}" for line in HOW_TO_ANSWER), ""]))


def _show_labelled(text: str, demo: bool) -> None:
    """Print a plan or draft, with the demo notice before and after it, because it can be long."""
    print("\n".join([_DEMO_NOTICE, text, _DEMO_NOTICE] if demo else [text]))


def _metrics(calls: Sequence[object], demo: bool) -> list[str]:
    label = [f"{LABEL}: these figures are not of a real model"] if demo else []
    cost = [] if demo or not calls else ["cost: not known here; multiply the tokens by your price"]
    return [*label, *describe_calls(summarize_calls(calls)), *cost]


def _call_failed(result: str, error: ModelError) -> int:
    print(f"{result} {explain(error)}", file=sys.stderr)
    return 1
