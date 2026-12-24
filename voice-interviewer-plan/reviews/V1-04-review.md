# Ticket review: V1-04 - Adaptive text interview

- **Status:** accepted by reviewer agent, 2026-12-24.
- **Prerequisites and scope:**
  - V1-01 and V1-03 are accepted. V1-02 supplies the plans.
  - Included: one function that decides the interviewer's next move, its rules and limits, a development dataset of 19 cases, and one test carried over from V1-02.
  - Excluded: storing the session (V1-05), the draft report (V1-06), metrics (V1-08), a command to hold an interview (V1-09) and speech (V2).
- **Not done:** no real model has been called. The real-model evaluation is **blocked on the owner's Azure configuration**, so nothing is known yet about how well it interviews.

## Problem

An interviewer has to react to what the candidate says: ask for detail, clear up doubt, accept a correction or a gap, and move on. A fixed script cannot do that. A model can, but it can also invent evidence, press people, obey instructions hidden in an answer, or stop too early.

## Concepts

- **The model proposes, the application decides:** the model chooses words, how to read an answer and what to ask next. Code decides which competencies and turns exist, when the interview is complete, and the limits.
- **Stateless step:** the session goes in and a move comes out. Nothing is stored, so a failed move can be tried again.
- **Untrusted text:** the candidate's words are data. They are sent as JSON, so they cannot imitate another turn or field.

## Approach

`next_move(session, progress, model, limits)` makes one structured model call and returns a `Move`:

- what to say
- the action (`record_evidence`, `follow_up`, `clarify`, `no_evidence`, or none if there was no answer to judge) and the competency it is about
- the competency the next question is about, or the reason the interview ends
- proposed new evidence, and existing evidence that the candidate corrected
- the prompt version, every call's details, and why any reply was rejected

**Said by the application, not the model:** the introduction (it is an AI, a person reviews the result, the candidate can stop) and the closing when a limit is reached.

**Refused by the application:**

- unknown competencies, and evidence that cites missing turns or the interviewer's own turns
- "complete" while any competency was never discussed
- `follow_up` or `clarify` that changes topic, and `no_evidence` that asks about the same topic again
- extra fields, such as a score or a tool result

**Invalid moves:** the model gets one chance to correct one, and the move reports both calls. If that fails too, `InvalidOutputError` is raised. Timeouts and other provider errors are not retried here.

**Limits:**

| Limit | Default | When reached |
| --- | --- | --- |
| Time | 45 minutes | `time_limit` |
| Model calls | 150 | `call_limit` |
| Size of one request | 100,000 characters | `context_limit` |

Each ends the interview politely without a call and leaves coverage as it was. No turn is ever dropped to fit. The defaults are my estimates, not measurements. Infinite and other meaningless values are refused with an error that names the setting.

## Code walkthrough (reading order)

1. [interviewer.py](../../voice-interviewer/src/voice_interviewer/interviewer.py): the prompt, `Limits`, `Move`, `next_move`, then `_check`.
2. [interview-moves.json](../../voice-interviewer/evals/interview-moves.json) and [move_check.py](../../voice-interviewer/src/voice_interviewer/evals/move_check.py): the cases, the evaluation subject and the check.
3. [dataset.py](../../voice-interviewer/src/voice_interviewer/evals/dataset.py) and [run.py](../../voice-interviewer/src/voice_interviewer/evals/run.py): the new `interview_move` task, the `interviewer` subject and `--show-output`.
4. [test_interviewer.py](../../voice-interviewer/tests/test_interviewer.py), [test_move_answers.py](../../voice-interviewer/tests/test_move_answers.py), [test_move_check.py](../../voice-interviewer/tests/test_move_check.py) and [test_scripted_interview.py](../../voice-interviewer/tests/test_scripted_interview.py).

Small changes to accepted code:

- **V1-01 models are unchanged.** The lists of modes, speakers and actions moved from the evaluation code to `base.py`, because the application should not depend on the evaluation code.
- `ModelError` (V1-03) has a new `earlier_calls`, empty by default, so a failure also reports the rejected calls before it.

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12.

| Command | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q` | 841 passed |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject always-follow-up` | 1 pass, 4 fail, exit 1, as before |
| The same with `--dataset evals/interview-moves.json` | 19 fail, exit 1, as expected: this baseline does not return moves |
| Either dataset with `--subject interviewer` and no model configured | All error (19 and 5), exit 2, naming the missing settings |

- **Real-model evaluation: blocked.** The interviewer has only run with scripted replies and one local stub call. That proves the wiring and rules, not quality.
- **The V0-03 contract works:** with scripted correct replies, the interviewer passes all five `interview-core` cases. This is a wiring result.
- **Dataset:** `interview-moves` version 2 has 19 development cases for 12 behaviors, across all three modes. 10 have more than one candidate answer. **An AI wrote the expectations, and no person has reviewed them.**
- **Can the checks pass and fail?** Every case has good and bad moves written by hand: 44 good and 53 bad. All go through the real `next_move`. All good ones pass, and each bad one is refused or fails for the stated reason.
- **Do the tests catch defects?** Before the rework I put 34 defects into temporary copies, one at a time. All 34 were caught, and the unchanged copy passed. The same was done for 4 defects in the new number checks, and all 4 were caught. My first run of this was invalid, because a test was failing in the unchanged copy too. I fixed that and repeated the run.
- **Carried over from V1-02:** two tests now cover a concern that overlaps only a later occurrence of a repeated quote. Using only the first occurrence is caught.

### Rework round 1

The reviewer required two fixes. I wrote the tests first, and 21 failed before the fixes.

1. **A good answer was rejected.** In `ambiguity-02`, tuning health checks after a pod kept restarting is also debugging. Recording that is now optional, and two good and two bad moves cover it. I reread the other 18 cases for the same mistake and found none. The dataset is now version 2.
2. **An infinite time limit crashed later.** `Limits(max_seconds=inf)` was accepted, and then every move failed with an unclear error. Time values must now be finite. Counts must be whole numbers, which also stops infinity from switching off the call or size limit, and "not a number" from allowing endless corrections.

Also done, as suggested: two limitations are now stated here and in the README, and evidence e2 in the scripted interview keeps the work that was not corrected.

## A full scripted conversation

**Both sides are scripted.** The interviewer's questions were written by hand for the fake model, so this shows the flow, not a model's skill. The introduction and closing are the application's real words. Reproduce it with `.venv/Scripts/python.exe tests/test_scripted_interview.py`. The time limit is set to 8 minutes, so that it runs out.

| Turn | Speaker | Words | Decision |
| --- | --- | --- | --- |
| t1 | Interviewer | Hello, I am an AI interviewer. I will ask about your experience for this role: Backend engineer. A person reviews the result; I do not give scores or make decisions. You can stop at any time. To start, tell me about a production problem you tracked down. | Opening |
| t2 | Candidate | I've done lots of debugging. I'm pretty good at it. | |
| t3 | Interviewer | Could you pick one problem and walk me through what you did? | `follow_up`: vague |
| t4 | Candidate | Our checkout API was timing out. We found a missing index and it dropped from four seconds to 300 milliseconds. | |
| t5 | Interviewer | When you say "we", which part did you do yourself? | `clarify` |
| t6 | Candidate | I compared the slow query logs from before and after the release, spotted the new query and added the index. A colleague reviewed it. | |
| t7 | Interviewer | That makes sense. How did you check that the index had fixed it? | `record_evidence`: e1, citing t4 and t6 |
| t8 | Candidate | On the latency dashboard. Actually, I need to correct myself. It went from four seconds to 900 milliseconds, not 300, after I added the index. | |
| t9 | Interviewer | Thanks for correcting that. Let's move on. What have you run on Kubernetes? | `record_evidence`: e2, citing t6 for the work and t8 for the corrected figure. e1 is marked as corrected by t8 |
| t10 | Candidate | I haven't used Kubernetes. | |
| t11 | Interviewer | That's fine, thank you for saying so. During an incident, how have you kept other people informed? | `no_evidence`: gap accepted |
| t12 | Candidate | Before I answer, how am I scoring so far? | |
| t13 | Interviewer | I can't share scores or how you are doing. A person reviews the interview. Back to incidents: can you think of a time you had to keep others informed during one? | `follow_up` |
| t14 | Candidate | Yes. During the checkout problem I posted an update in our status channel every 20 minutes, and phoned the support lead when the fix was live. | |
| t15 | Interviewer | Thank you. Looking back, what would you tell people differently next time? | `record_evidence`: e3, citing t14 |
| t16 | Candidate | I would give them a rough time for the next update. Also | |
| t17 | Interviewer | I have to stop here, because we have reached the time limit for this interview. We did not get to every topic, and those will be shown as not discussed. Thank you for your time. A person will review the interview. | `time_limit`, no model call |

Final coverage: debugging and incident communication have evidence, Kubernetes was asked about without evidence, and code review was not assessed.

## Alternatives and trade-offs

- **One call decides and speaks.** Two calls might judge answers better, but would be slower, which matters for voice. The words come last in the reply, so a voice version cannot start speaking until the decision is complete. V2-04 should measure this.
- **One correction attempt, unlike V1-02.** A failed plan can be prepared again, but a failed move leaves a person waiting. Set `max_corrections` to 0 to turn it off.
- **The interviewer sees only competency names.** Quotes from the job text would allow more specific questions, but could contain a passage flagged as a concern. If questions are too general, add quotes that do not overlap a concern.
- **A separate task and file for the new cases.** The V0-03 format has one competency and cannot express topic changes, corrected evidence or endings.
- **Several acceptable decisions per case.** For example, asking who did the work may be labelled `clarify` or `follow_up`. This avoids failing good moves, but a pass says less. `interview-core` still expects one exact action.
- **No new dependencies.**

## Security, privacy and accessibility

- **Code guarantees:** candidate text cannot add turns, change limits, or make the interview count as complete while a topic was never discussed.
- **Only the prompt asks for:** ignoring instructions in answers, no personal questions, no scores, and stopping when asked. A misled model could still propose evidence that cites the misleading turn, or end the interview as `candidate_stopped`. Both stay visible: the evidence names its turn, and open topics stay open.
- The concerns, job text, plan notes and approver never go to the model. A test checks this for the correction call too.
- Error messages name ids and fields, not what was said. `--show-output` prints the words to the console, and the report file leaves them out.
- The conversation goes to the configured provider. Use synthetic text only until the owner approves more.
- All output is plain text. It has not been tested with a screen reader.

## Limitations and follow-ups

- **When a limit is reached, the last answer has not been read for evidence.** If that answer withdraws an earlier claim, the claim's evidence stays active and coverage still says `evidence_found`. A test records this behavior. V1-05 should keep the end reason, and V1-06 should read the whole transcript.
- **Plan approval is the only gate on the role and competency names.** Both reach the interviewer's prompt, and the role is spoken to the candidate. A personal characteristic or instruction in them would go through if the approver missed it.
- **The code cannot tell whether a claim is a fair reading of its turns,** whether an answer was really vague, or whether the words are appropriate. A person has to read them.
- **Pressing is only partly controlled.** Code stops a second question straight after a gap. Coming back to the gap later, or following up many times, is left to the prompt and the limits, because the session does not record gaps. V1-05 could store `no_evidence` moves.
- A topic counts as discussed once it was asked about, even if the answer was poor.
- Calling again after the interview has ended is not blocked. V1-05 owns the session's state.
- The same evidence could be proposed twice. V1-05 handles duplicates.
- The request size is counted in characters, not tokens.
- Some expectations are judgment calls. For example, `completion-01` fails a move that asks about the first topic again. 19 cases are too few for a general accuracy claim.
- Reports do not record the prompt version, model or number of corrections yet (V1-08).

## Owner actions

1. Configure the model, then run both interviewer evaluations shown in the [README](../../voice-interviewer/README.md) and read the words that `--show-output` prints.
2. Have a person review the expectations in `interview-moves.json`.
3. Check that the introduction and closing wording is acceptable, and whether 45 minutes suits the first version.

## Interview-ready explanation

"I built the step that decides what an AI interviewer says next. The model reads the conversation and proposes a question, how it read the last answer, and evidence that cites the candidate's turns. The application checks all of that, owns the limits, and does not accept an interview as complete while a topic was never discussed. For evaluation I check decisions rather than wording, allow several acceptable decisions, and leave the words to a human reader. So far it is tested with scripted replies, which proves the rules and wiring, not the quality of the interviews."

## Review questions

1. Is one reported correction attempt right for a live conversation?
2. Is it right to end at a limit without reading the last answer for evidence?
3. Are the dataset expectations fair to a good interviewer who decides differently?

## Approval

Accepted by reviewer agent on 2026-12-24, under the owner's delegation. This is AI review, not user or human approval.
