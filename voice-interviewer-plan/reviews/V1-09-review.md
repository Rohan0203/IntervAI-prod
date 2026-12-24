# Ticket review: V1-09 - Runnable text interview and tester guide

- **Status:** accepted by reviewer agent, 2026-12-24.
- **Prerequisites and scope:** V1-06 and V1-08 are accepted. Included: terminal commands, the scripted demo, a tester guide, and a way past an answer that can never get a reply. Excluded: web UI, voice, accounts, the real-model run (V1-07) and storage for a service (V3-02).
- **Not done:** no real model or provider was called.

## Problem

All parts existed, but only code could use them. The owner needs to try the first version without knowing the code, first offline and then with their own model.

## Concepts

- **User acceptance testing:** the person who asked for the product tries it on real tasks. They need steps with expected results, and a clear line between a demo and the real thing.
- **Configuration at the edge:** only the commands read settings. The interview code gets a model and does not know which one, so the demo and a real model run the same code.

## Approach

`python -m voice_interviewer` with `check`, `plan`, `approve`, `interview`, `resume`, `report` and `list`. The only options are `--demo` and `--mode`, both for `plan`.

| Need | Solution |
| --- | --- |
| A demo cannot pass for a real result | `--demo` is given once, for the plan. The name `demo-plan-1` is part of what is approved, and all that follows takes its mode from it. Every output says `SCRIPTED DEMO`, also inside the claims and summary. A renamed file is refused |
| Approval | Shows the plan, then asks for a name and the word `approve`. It stores the plan that was shown. A missing or outdated approval stops `interview` |
| Leaving | `/stop` works at every prompt without a model call. Ctrl+C, end of input and a closed window can be resumed, and the time away does not count |
| Nothing is lost | Each answer is saved before the model is called. Lines written but not sent are kept as an unread answer |
| Several lines | An empty line sends. An empty line inside a pasted text does not |
| Limits | One place (`Limits`), shown at the start, stored in the record and fixed for that interview. New: 10,000 characters for one answer. A longer one is kept, and a shorter one is asked for |
| Errors | One sentence on what to do, plus the error type. No traceback, key or conversation |

### Decision: an answer the filter always blocks

After any failed reply, the candidate can try again, `/skip` or `/stop`. `/skip` makes no model call. The interviewer says that it could not read the answer and asks for other words or another topic. The answer is kept, shown as `NOT READ` in the draft, never sent again and never judged. The model cannot cite it either.

- **Trade-off:** the interviewer does not know what was said, so a correction in that answer is not applied. The draft warns about this.
- `/skip` is offered for every failure, because Azure's real code for a blocked prompt is not confirmed yet.
- **Not chosen:** replacing the answer, because that would delete what was said, or letting the model choose the next question, because that needs a prompt change and another call.

## Code walkthrough (reading order)

1. [cli.py](../../voice-interviewer/src/voice_interviewer/cli.py): the commands.
2. [terminal.py](../../voice-interviewer/src/voice_interviewer/terminal.py): `hold_interview`. Each round reads the stored record, so a new start, a retry and a resume take the same path.
3. [conduct.py](../../voice-interviewer/src/voice_interviewer/conduct.py): `skip_answer` and `keep_answer`. [interviewer.py](../../voice-interviewer/src/voice_interviewer/interviewer.py): `ask_again` and the `unread` answers.
4. [files.py](../../voice-interviewer/src/voice_interviewer/files.py): one JSON file for each item. [demo.py](../../voice-interviewer/src/voice_interviewer/demo.py): the script.
5. [Tester guide](../../voice-interviewer/docs/tester-guide.md) and [test_cli.py](../../voice-interviewer/tests/test_cli.py).

**Changes to existing code**

- `take_step` no longer takes `limits`. They are given to `create_session` and stored.
- `config` refuses a key that was pasted into the endpoint or deployment setting.
- A stored history that starts with `abandoned` or `failed` now gives a clear error instead of `IndexError`. This was a V3-02 carry-over, needed here for damaged files. The file store also checks that a record loads before saving it.
- The Azure adapter waits in short steps, see below.
- Prompts and prompt versions did not change.

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12.0.

| Check | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q`, test files split into four groups | 531 + 433 + 431 + 22 = **1417 passed**, none failed or skipped (1336 before). The MLflow group (22 tests) hit my 9-minute limit in the first run, next to the other groups. Run again alone, it passed in 6 minutes 12 seconds |
| Offline steps of the guide, as written, in a new Windows PowerShell 5.1, in the real folder with spaces. Answers were piped in instead of typed | All seven steps gave the described result. Exit codes 0, 2 (refused, as intended), 0, 0, 0, 0, then 0 for `list` and 2 for `check` without settings. The delete commands left nothing behind |
| Demo in a real Windows console, with keys sent by a script | A pasted text with an empty line stayed one answer. A line of 6,003 characters was kept whole |
| Ctrl+C in a real console during a slow call to a local stub | **Found a defect:** nothing happened for 27 seconds, until the reply came. After the fix it left in 0.9 seconds and kept the answer |
| Ctrl+C at a prompt | The unsent line was kept. The script had to send Enter after Ctrl+C, so **a real key press at a prompt is not confirmed** |
| Wrong key, rate limit, timeout, server error, empty, malformed and blocked replies, with a local stub | Clear message, answer kept, resumed afterwards, no key in output or files |
| Any run with a real model | **Blocked**, not run |

**Skipped at the owner's request, to save tokens:** the seeded-defect round, repeated full suite runs, and further edge cases. So how well the new tests catch defects was not measured.

**Not run:** creating a new `.venv` and installing packages, because that needs the network. Part 2 of the guide, because it needs a real model. For part 2, a test only checks that the `python -m voice_interviewer` commands and options exist.

No evaluation cases were added, because no prompt or model behavior changed.

## Alternatives and trade-offs

- **JSON files instead of a database:** easy to read and delete, and damage affects one item. A lock keeps a second window out. It is not meant for a service.
- **Home folder instead of the project folder:** the project is in OneDrive, which would upload the interviews.
- **An empty line sends,** so each answer needs Enter twice. Sending on every Enter would split a pasted answer over several questions.
- **The demo does not read answers.** Its claims only repeat the candidate's words, so it cannot say something false about them.

## Security, privacy and accessibility

- The candidate is told before the start that this is an AI, where text is stored, where it is sent, and that a person must review the result.
- Stored files are not encrypted. There is no sign-in, so the name on an approval is what someone typed.
- `check` shows the address and deployment, never the key.
- Plain text without colors. Not tested with a screen reader.

## Limitations and follow-ups

- The time limit is checked when an answer is sent, and an interview that reached a limit cannot go on.
- A line that was not finished with Enter is lost on Ctrl+C.
- The check for pasted text works on Windows only. The commands were not run on macOS or Linux.
- An unfinished answer kept by Ctrl+C is sent as it is after a resume.

## Interview-ready explanation

"I made an AI interviewer usable for a non-developer. The same commands run a scripted demo or a configured model, and the demo label is part of the approved plan, so results cannot be mixed up. Every answer is stored before the model is called, so a crash, a timeout or a content filter does not lose it. A blocked answer can be skipped and is reported as not read, not as a bad answer. Testing in a real console showed that Ctrl+C had no effect during a model call on Windows, which unit tests had not shown. It has only run on scripted replies and a local stub, so it says nothing about model quality."

## Review questions

1. Is `/skip` after every kind of failure right, or only after a blocked answer?
2. For the owner: is 10,000 characters for one answer a good limit?
3. For the owner: is the home folder the right place for interviews, and how long may they stay there?

## Approval

Accepted by reviewer agent on 2026-12-24, under the owner's delegation. This is AI review, not user or human approval.
