# Ticket review: V1-05 - Session state and evidence recording

- **Status:** accepted by reviewer agent, 2026-12-24.
- **Prerequisites and scope:**
  - V1-01 and V1-04 are accepted.
  - Included: a session store with an in-memory version, the session lifecycle, one function that runs a step of the interview, and the items carried over from earlier reviews.
  - Excluded: the draft report (V1-06), metrics (V1-08), a command to hold an interview (V1-09), sign-in (V3-01) and keeping sessions after a restart (V3-02).
- **Not done:** no real model has been called. These results show that the rules work, not that the interviews are good.

## Problem

A model's context is not a reliable record: it can be cut, misread or lost when a call fails. The application needs its own record of what was said, which evidence was recorded, how the interview ended and what was never read. That record must survive failed calls, repeated requests and two requests at once.

## Concepts

- **State machine:** a session has one status at a time, and only listed changes between statuses are allowed.
- **Idempotency:** sending the same request twice has the same effect as sending it once. A lost connection can then be handled by sending again.
- **Optimistic concurrency:** nobody locks the session while the model thinks. Each save says which version it is based on, and a save based on an old version is refused and redone.
- **Authorization vs authentication:** this ticket checks that a session belongs to the given user id. It does not check who the user really is.

## Approach

`take_step(store, model, user_id=..., session_id=..., request_id=..., answer=...)` does three things:

1. It stores the candidate's answer.
2. It asks the interviewer for the next move, with no lock held.
3. It stores the reply, its evidence, the judgement and any status change in one save.

**Lifecycle**

| From | To |
| --- | --- |
| `created` | `in_progress`, `finished`, `abandoned`, `failed` |
| `in_progress` | `finished`, `abandoned`, `failed` |
| `finished` as `candidate_stopped`, `abandoned`, `failed` | By an explicit resume, the status before the end: `in_progress`, or `created` if no question was asked yet |
| `finished` as `all_covered` or at a limit | Nothing |

- `finished` always has a reason: `all_covered`, `candidate_stopped`, `time_limit`, `call_limit` or `context_limit`.
- An ended session takes no turns or evidence.
- I judged a resume necessary. The model can mistake "let's leave that topic" for a wish to stop, and a disconnect or an outage is not the candidate's choice. Each resume is an entry in the history.

**When something goes wrong**

| Event | Result |
| --- | --- |
| The model call fails | The answer and the call details are kept. Nothing else changes. Repeating the request continues without adding the answer again |
| The same request is sent again | The stored reply is returned without a model call |
| The same request id has a different answer | `RequestMismatchError` |
| A new answer arrives while one waits for its reply | `SessionStateError`, naming the request to repeat |
| The same request runs twice at once | One reply is stored, both callers get it, and both calls are counted |
| The session is closed while the model is thinking | The late reply is not stored. The answer is listed as unread |
| The session is missing, or belongs to someone else | The same error and text for both |

**Time:** the clock starts when the first question is stored and stops when the interview ends. This also holds for a session that was closed before its first question and resumed. Silences, model calls and failures count, because the application cannot tell why it is quiet. Time between an end and a resume does not count. There is no separate pause: close as `abandoned`, then resume.

**What V1-06 and V1-08 can read from the record**

- `unread_answers()`: answers no model has read. At a limit this names the last answer, so nobody assumes that a withdrawal in it was applied.
- `gaps()`: competencies the interviewer left because the candidate had nothing to offer, with the answer. This separates "said they have not done it" from "asked but not answered yet".
- `calls`: for each call, the prompt version, provider, deployment, latency, attempts, tokens and error type. It holds nothing that was sent or said.

## Code walkthrough (reading order)

1. [conduct.py](../../voice-interviewer/src/voice_interviewer/conduct.py): `take_step`, then `_with_answer`, `_with_reply` and `_update`.
2. [record.py](../../voice-interviewer/src/voice_interviewer/record.py): `SessionRecord`, its consistency rules, and `check_follows`, which says what a new version may change.
3. [store.py](../../voice-interviewer/src/voice_interviewer/store.py): the `SessionStore` interface and the in-memory store. It keeps JSON, so callers never share objects with it.
4. [test_conduct.py](../../voice-interviewer/tests/test_conduct.py) and [test_store.py](../../voice-interviewer/tests/test_store.py). V3-02 can add its store to `STORES` and must pass the same store tests.
5. [test_scripted_interview.py](../../voice-interviewer/tests/test_scripted_interview.py): the whole interview, now through the store.

**Carried over from earlier reviews**

- Pydantic's old `copy()` now raises `TypeError` in [base.py](../../voice-interviewer/src/voice_interviewer/base.py), because it skips validation.
- The approved plan, including its approval, cannot be changed in a saved session.
- The V1-01 review now says that the approver's name and time are outside the digest. Its acceptance text is unchanged.
- Unread answers and gaps are recorded, as described above.
- The bad move citing `("debugging", "t2 t4")` for `ambiguity-02` was added. It fails for the expected reason.
- A claim that repeats a current one exactly (same competency, turns and words) is stored once. V1-04 left duplicates to this ticket.

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12.

| Command | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q` | 950 passed (841 before this ticket) |
| `.venv/Scripts/python.exe -m pytest -q tests/test_conduct.py tests/test_store.py`, three times in a row | 104 passed each time. These include the tests with several threads |
| `.venv/Scripts/python.exe tests/test_scripted_interview.py` | Prints the interview and final state |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject always-follow-up` | 1 pass, 4 fail, exit 1, as before |
| The same with `--dataset evals/interview-moves.json` | 19 fail, exit 1, as before |

- **Test first:** both new test files failed to import before the code existed.
- **Two real bugs found by tests.** In my first version, a late reply could be attached to a newer answer, and repeating an old request while a newer one waited started a model call. I wrote a test for each, saw both fail, and fixed the code.
- **Whole interview through the store:** the model times out once on the answer with the correction, and every request is also sent twice. The final state has 17 turns, each answer once, e1 corrected by t8, a Kubernetes gap at t10, t16 unread, 9 calls with one timeout, and `time_limit`.
- **Do the tests catch defects?** I put 32 defects into temporary copies, one at a time. 31 were caught. The missed one removed the retry after a save conflict. I added a test, and that defect is now caught. I did not rerun the other 31 after adding it. The unchanged copy passed both times.
- **One-off checks by script:** the README example runs as written. A step takes about 0.2 seconds of application time with 300 turns, and under 0.02 with 41. An answer with broken Unicode is refused before anything is stored.
- **Secrets:** a pattern search of the source, tests and README found no matches.
- **Evaluation cases:** none were added. Nothing sent to the model changed.

### Rework round 1

The reviewer required one fix. I wrote the tests first, and 8 failed before it.

1. **A resume could use up the interview before it began.** A session that was closed before its first question went to `in_progress` when resumed, so its clock ran without a question. Opened 46 minutes later, it ended at once at the time limit. A resume now goes back to the status before the end, which is `created` here, and `in_progress` requires a first question. Tests cover all three ways of closing, with a failed opening and with none.

Also done, as asked:

- **Answers that are always blocked:** now stated as a limitation and in the README. A test confirms that all three ways of closing work and list the answer as unread.
- **Latency that cannot be saved:** call details with an infinite or "not a number" latency are refused when they are created. Before, such a session could be saved but not loaded.
- **Two older tests** for final end reasons would have passed for the wrong reason after the fix. I corrected them, and they now cover all three limits.
- I put 5 defects into temporary copies of the new code, one at a time. All 5 were caught, and the unchanged copy passed. The 32 earlier defects were not rerun.

## Alternatives and trade-offs

- **Versions instead of a lock for each session.** A lock would prevent a double call when one request is sent twice at once, but it needs a timeout for when its holder dies, and is harder with a shared database. The cost here is an occasional second model call, which is counted.
- **The step refuses a second answer instead of queueing it.** This keeps the order of turns certain. V2 has to decide what happens when a candidate goes on talking.
- **The whole record is saved each time.** It is simple and cannot be half written. It gets slower as the interview grows, which is fine at this size.
- **Coverage keeps its three statuses.** A fourth one for gaps would change what the model is sent and need a new prompt version, so gaps are separate.
- **No new dependencies.**

## Security, privacy and accessibility

- Every operation checks ownership, but trusts the user id it is given. V3-01 must supply a verified one.
- Session ids are random, so a taken id does not reveal another person's session.
- Error messages name ids and statuses, not what was said. A test checks this for a reused request id.
- The record holds the full conversation in memory. Synthetic text only.
- There is no user interface, so accessibility has not changed.

## Limitations and follow-ups

- Sessions are lost when the process ends (V3-02).
- **Nothing closes a session by itself.** A candidate who leaves stays `in_progress` until something calls `close_session`, or until the next answer reaches the time limit.
- **An outage uses up interview time.** If the model is down for longer than the time left, the next attempt ends the interview at the time limit, with the answer listed as unread.
- **An answer the content filter always blocks leaves the session stuck.** Repeating the request fails each time, and a rephrased answer is refused. The only way out for now is to end the interview, which lists the answer as unread. Resuming brings the same answer back. A way to withdraw or replace such an answer is still to be designed.
- **Limits are passed to each step and not stored.** The caller must pass the same ones throughout. V1-09 should set them in one place.
- A gap is the model's reading of an answer. `no_evidence` also covers "had a fair chance to be specific", so V1-06 should show the answer and not write "the candidate cannot do this".
- The same claim in different words is stored twice.
- If a call ends in an error that is not a `ModelError`, such as a bug, the answer is kept but the call is not counted, because it has no details.

## Interview-ready explanation

"I built the system of record for an AI interview. The answer is saved before the model is called, so a failed call loses nothing and the same request can be sent again. The reply and its evidence are saved together, and each save names the version it is based on, so two requests cannot overwrite each other, without locking anything while the model thinks. The record also says what was not done, such as an answer nobody read because time ran out. It is tested with scripted replies and in memory only, so it shows that the rules work, not the quality of the interviews."

## Review questions

1. Is it right that `candidate_stopped`, `abandoned` and `failed` can be resumed, but limits and completed interviews cannot?
2. Is it right that silences and outages count as interview time?
3. Is an occasional double model call acceptable when the same request is sent twice at once?

## Approval

Accepted by reviewer agent on 2026-12-24, under the owner's delegation. This is AI review, not user or human approval.
