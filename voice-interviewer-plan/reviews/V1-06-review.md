# Ticket review: V1-06 - Evidence-linked draft and text end-to-end eval

- **Status:** accepted by reviewer agent, 2026-12-24.
- **Prerequisites and scope:**
  - V1-02, V1-04 and V1-05 are accepted.
  - Included: the draft report, its text for a reviewer, a dataset for drafts, and a command that runs synthetic cases from job text to draft.
  - Excluded: a real-model run (V1-07), metrics (V1-08), a command for a person to hold an interview (V1-09), and a review workflow (V3-06).
- **Not done:** no real model has been called. **The real-model evaluation is blocked** until the owner supplies an approved model. These results show that the rules work, not that the drafts are good.
- **How it was built:** one developer agent was stopped partway. A second one reviewed that work, kept most of it, fixed five problems and added the missing tests and documents.

## Problem

A fluent summary can hide where a statement comes from, use a claim the candidate took back, or turn "we did not ask" into "cannot do it". A reviewer has to see what was said, what a model concluded from it, and what is still unknown.

## Concepts

- **Grounded summarization:** each statement names the evidence or answer it rests on, so a person can look it up.
- **Validation is not truth:** software can check that a citation exists and still stands. It cannot check that the cited words support the sentence. A person has to compare them.
- **End-to-end test:** it runs all the parts in order. It finds mistakes where parts meet, which tests of single parts miss.

## Approach

`prepare_draft(record, model)` turns an ended interview into a `Draft`. `render_draft(draft)` gives the text a person reads.

| Part | Made by | Type |
| --- | --- | --- |
| Coverage, how the interview ended, unclear plan items | Code, from the record | `Competency`, `StatusChange`, `Requirement` |
| Evidence with the candidate's exact words; corrected or withdrawn claims | Code, from the record. The interview model worded the claims | `Evidence` |
| Gaps, answers that were never read, and a last question without an answer | Code, from the record | `Gap`, `UnreadAnswer`, `UnansweredQuestion` |
| Short summary | Model, one call | `Statement` |
| Inferences | The same call | `Inference` |

**Rules for the model's part**

- A statement must cite current evidence or a candidate's answer. An inference must cite current evidence for its competency.
- One citation that is invented, withdrawn, of the interviewer's words or of an unread answer rejects the whole analysis, with the reason. Nothing is dropped or repaired.
- The reply has no field for a score or decision.
- **A plain verdict is refused.** That is a sentence that is, from its first word, a decision or rating about the candidate, such as "We should hire them", or only a competency with a score.
- **A possible verdict is kept and marked `! CHECK`.** Words such as "reject" or "9/10" can also describe the work, so they never cost the summary.
- What code can only suspect is kept and marked `! CHECK`, for example a cited answer that was corrected later, or a word about the person and not the work.

**Failure and uncertainty**

| Situation | What the draft shows |
| --- | --- |
| The call fails or the reply is rejected | All facts, and `NO AI SUMMARY AND NO INFERENCES` with the reason |
| No answer was read | The same, without a model call |
| An answer was not read, for example at the time limit | A notice at the top that it could withdraw anything, and a warning next to the evidence, statements and gaps for the competency it was asked about |
| The last question was not answered | The question is quoted at the top and named at its topic, also if the topic has earlier answers or evidence. Never a negative finding |
| Something is marked or missing below | It is listed and counted under `CHECK THESE FIRST` |
| An answer is 80 characters or shorter | It is shown with its question |
| The candidate volunteered a claim and withdrew it | The gap says that no question was asked, and names the withdrawn claim |

Plan concerns are left out of the draft and of what the model gets. All text from the candidate, plan or model stays on one line and uses the escaping from `planning.py`, so it cannot imitate a heading or notice.

**The end-to-end command** makes a plan, approves it automatically, holds the interview with a scripted candidate, writes the draft and checks it. The candidate answers by topic, so any interviewer can hold the interview. The approver is named `AUTOMATED APPROVER OF A SYNTHETIC TEST RUN - NO PERSON HAS READ THIS PLAN`. The report gives the result of each stage for each case and in total. It leaves out what was said, unless `--include-text` adds the plans, conversations and drafts for a person to read, with a note to treat the file like a transcript.

## Code walkthrough (reading order)

1. [draft.py](../../voice-interviewer/src/voice_interviewer/draft.py): the types from `Gap` to `Draft`, then `_citation_problems`, `doubts`, `prepare_draft`, `_facts` and `render_draft`.
2. [end_to_end.py](../../voice-interviewer/src/voice_interviewer/evals/end_to_end.py): `run_case`, `_check` and `ScriptedCandidate`.
3. [draft_check.py](../../voice-interviewer/src/voice_interviewer/evals/draft_check.py) and the two new tasks in [dataset.py](../../voice-interviewer/src/voice_interviewer/evals/dataset.py).
4. Cases: [interview-drafts.json](../../voice-interviewer/evals/interview-drafts.json) (12) and [end-to-end.json](../../voice-interviewer/evals/end-to-end.json) (3). The [fake replies](../../voice-interviewer/evals/end-to-end-fake-replies.json) are a separate file and are not expected results.
5. Tests: [test_draft.py](../../voice-interviewer/tests/test_draft.py), [test_draft_answers.py](../../voice-interviewer/tests/test_draft_answers.py), [test_draft_check.py](../../voice-interviewer/tests/test_draft_check.py), [test_fresh_draft_answers.py](../../voice-interviewer/tests/test_fresh_draft_answers.py) and [test_end_to_end.py](../../voice-interviewer/tests/test_end_to_end.py).

In `planning.py`, only `_line` was renamed to `one_line`, so the draft can use it.

**Fixed in the partial work**

1. A statement that cited only an answer did not get the warning about an unread answer. One that cited the evidence did.
2. A stored draft could name an answer that does not exist in a gap or unread entry. It loaded, and showing it would have crashed.
3. A claim that was volunteered and withdrawn looked like a topic that never came up.
4. If the interview failed at its first question, the report also counted the draft as failed.
5. The report did not name the prompt versions, and `--show-output` did not show the plan.

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12.0.

| Command | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q` with the 25 test files split into four groups that ran at the same time | 280 + 375 + 241 + 353 = 1249 passed, none skipped (950 before this ticket) |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.end_to_end --dataset evals/end-to-end.json --fake-replies evals/end-to-end-fake-replies.json --show-output --report <file>` | 3 pass, exit 0. **Scripted fake** |
| The same with `--configured-model` and no settings | Refused with the names of the missing settings, exit 2 |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.run --dataset evals/interview-drafts.json --subject always-follow-up` | 12 fail, exit 1. Expected: it does not write drafts |
| The same with `interview-core`, `interview-moves` and `plan-preparation` | 1 pass and 4 fail; 19 fail; 12 fail. This subject is expected to fail |
| `interview-drafts` v2 and `end-to-end` v2 with a real model | **Blocked**, not run |

- **Good and bad answers:** 42 good and 37 bad analyses, written by hand, go through the real draft code. Each of the 12 cases has at least three good and two bad ones. Good ones with different wording pass, and bad ones fail for the stated reason.
- **Configured model path:** a test runs all three cases through the real Azure adapter against a local stub. Nothing in the cases or code changes, and the output is not labelled as scripted.
- **Test first:** I wrote tests for the five fixes before the code and saw them fail. The first developer's order of work is not known.
- **Do the tests catch defects?** In the first round I put 19 defects into temporary copies, one at a time, and in the rework 12 more into the new code. All were caught, and the unchanged copies passed. The first 19 were not rerun.
- **Secrets:** a pattern search of the source, tests, datasets and README found no matches.

### Rework round 1

The reviewer required four fixes. I wrote the tests first and saw them fail.

1. **An unanswered last question was not mentioned** if its topic had an earlier answer. It is now a fact of its own, as in the table above.
2. **An empty scripted run was not labelled as fake.** The label now comes from the chosen source and not from the replies.
3. **The word list missed plain verdicts and rejected good summaries.** It is now two rules: refuse plain verdicts, mark possible ones.
4. **Good analyses failed the dataset checks.** The cause was that a rule looked for a word anywhere, such as "failed" or "review". Most rules now need the candidate as the subject ("they lack"), or apply only to a statement that cites a certain answer, through the new field `cites`. Marks about words no longer fail a case. Both datasets are now version 2.

The optional items are done too: the count at the top, the question beside short answers, and `--include-text`.

**Result on fresh answers.** After the rules were finished, I wrote new answers and ran them once:

| Fresh set | Judged correctly at first run |
| --- | --- |
| Good analyses, three for each case | 36 of 36 passed |
| Bad analyses, three for each case | 27 of 36 failed |
| Harmless statements | 24 of 24 kept, 10 of them marked |
| Verdicts | 17 of 24 refused, 1 more marked |

- **After that run I made one change:** "The company should hire this candidate" is now refused. With it, 28 of 36 and 18 of 24 are judged correctly, but those two are no longer fresh.
- The other misses are listed in the test file. They are wordings such as "They deserve the job" and "They run the coaching programme for all agents".
- **I wrote both the rules and the fresh answers,** so expect worse results on someone else's.

While testing I also found that a very long claim with many blank lines made the new rule extremely slow. It now checks one sentence at a time, and a test covers this.

### One full draft, SCRIPTED

**Every model reply behind this draft was written by hand. It is not model output.** Case `flow-correction-01`, copied from the run above.

```text
DRAFT FOR HUMAN REVIEW - AI-GENERATED, NOT VALIDATED
This draft is AI-generated and unvalidated, and a person must review it. It is not an assessment result and must not decide anything about the candidate.
SCRIPTED FAKE: replies behind this draft came from a script, not from a real model.
The software checked that citations exist and still stand. It cannot check that they support the text.
Compare each claim, summary point and inference with the candidate's words.

Session: 2edfbe1edecb400bbb3cc1a3f8b17766, record version 13
Plan: plan-1699cc54038e, version 1, mode screening
Plan approved by: AUTOMATED APPROVER OF A SYNTHETIC TEST RUN - NO PERSON HAS READ THIS PLAN
Role: Backend Engineer
Interview model: fake / fake, prompt interview-prompt-1
Analysis model: fake / fake, prompt draft-prompt-1
How the interview ended: the interviewer ended it after every competency had come up (all_covered), 2026-12-24 14:54+00:00

CHECK THESE FIRST: 1
! THE PLAN IS AMBIGUOUS: Kubernetes (competency-2, to be assessed). This is about the role.
    Note: Decide whether this team requires Kubernetes.
    Job text: "Kubernetes experience is a plus or required, depending on the team."

COVERAGE: 3
- Finding and fixing faults in live services (competency-1): evidence was recorded
- Kubernetes (competency-2): asked about, no current evidence
- Keeping other teams informed during incidents (competency-3): evidence was recorded

EVIDENCE, IN THE INTERVIEW MODEL'S WORDS, WITH THE CANDIDATE'S OWN: 2
- e2, competency-1: Compared slow query logs, found a new query without an index and added one. Load time fell from four seconds to 900 ms, watched on a dashboard for a week.
    t4: "Our booking page took four seconds. I compared the slow query logs from before and after a release, spotted a new query without an index and added one. It went down to 300 milliseconds."
    t6: "I watched the latency dashboard for a week. Actually, I need to correct myself: it went down to 900 milliseconds, not 300."
- e3, competency-3: Posted updates every 20 minutes while a page was slow and phoned the harbour desk when it was fixed.
    t10: "When the booking page was slow, I posted an update in our status channel every 20 minutes, and phoned the harbour desk when the fix was live."

CORRECTED OR WITHDRAWN BY THE CANDIDATE, DO NOT USE: 1
- e1, competency-1, no longer stands: Compared slow query logs, found a new query without an index and added one. Load time fell from four seconds to 300 ms.
    t4: "Our booking page took four seconds. I compared the slow query logs from before and after a release, spotted a new query without an index and added one. It went down to 300 milliseconds."
    Corrected or withdrawn in t6. Current evidence that cites t6: e2
    t6: "I watched the latency dashboard for a week. Actually, I need to correct myself: it went down to 900 milliseconds, not 300."

GAPS, WHICH ARE UNKNOWN AND NOT NEGATIVE FINDINGS: 1
- Kubernetes (competency-2): The interviewer moved on after this answer. That is its reading of the answer, so check it.
    t8 was asked: "Thank you for correcting that. Let's move on. What have you run on Kubernetes?"
    t8: "I haven't used Kubernetes. We run on plain virtual machines."

AI SUMMARY OF WHAT THE CANDIDATE SAID: 3
- summary 1: The candidate traced a slow booking page to a query without an index and added the index. They gave the result as 900 ms, down from four seconds.
    Cites: e2
- summary 2: During that problem they posted updates every 20 minutes and phoned the harbour desk when it was fixed.
    Cites: e3
- summary 3: They said that they have not used Kubernetes.
    Cites: t8

AI INFERENCES, WHICH GO BEYOND WHAT THE CANDIDATE SAID: 2
- inference 1, competency-1: Comparing logs from before and after the release suggests a methodical search for the cause.
    Cites: e2
- inference 2, competency-3: Phoning the desk as well as posting may show that they think about who needs to know.
    Cites: e3

OTHER ANSWERS, NOT QUOTED ABOVE: 1
    t2 was asked: "Hello, I am an AI interviewer. I will ask about your experience for this role: Backend Engineer. A person reviews the result; I do not give scores or make decisions. You can stop at any time.\n\nTo start, tell me about a fault in a live service that you tracked down."
    t2: "I've done lots of debugging. I'm pretty good at it."
```

## Alternatives and trade-offs

- **Reject the whole analysis instead of removing the wrong statement.** Removing it would hide that the model made something up. The cost is losing good statements too, but the facts remain and the call can be repeated.
- **No automatic second try.** The interviewer gets one, because a candidate is waiting. Here a person can run it again. A real-model run will show whether it is needed.
- **A word list for ratings and recommendations.** It is simple and predictable, but it misses other wordings. "They should be rejected" is refused even if "they" are orders. Fewer refusals mean that more is left to the reviewer. Asking a second model to judge would need its own evaluation.
- **Unread answers are shown to the reviewer but not to the model.** One may be unread because the provider's filter blocks it, and it would then block the draft too.
- **No new dependencies.**

## Security, privacy and accessibility

- The draft contains what the candidate said, so treat it like the transcript. The evaluation report does not, unless `--include-text` was used.
- `--configured-model` must be chosen explicitly, because it sends the synthetic cases to the provider and may cost money.
- Hidden instructions in an answer are sent to the model as data, and the prompt says not to follow them. That is not a guarantee.
- The draft is plain text with no color or symbols that carry meaning alone. It has not been tested with a screen reader.

## Limitations and follow-ups

- **A valid citation can be attached to a false sentence.** A test documents this. The draft tells the reviewer to compare.
- **Verdicts, blame and personal remarks in other words get through.** On fresh examples the checks missed 9 of 36 bad analyses and 7 of 24 verdicts at the first run. Most misses have no mark, so the reviewer must read every statement.
- Evidence ids such as `e1` repeat in every session. Code rejects evidence that belongs to another session, but if a model gave `e1` and meant another interview, code could not tell. The model only ever gets one session.
- An unread answer is tied to a competency by the question before it. It may be about something else, which the notice at the top says.
- The record does not say which model made the plan, so the draft cannot either. If only the plan was scripted, the draft has no scripted label.
- The request for the draft has no length limit of its own. If it is too long, the provider refuses it and the facts remain.
- The end-to-end set has three cases, and the scripted candidate matches keywords. An unusual question may get "I have nothing to add to that."
- An AI wrote all expectations. **No person has reviewed them.**

## Interview-ready explanation

"I built the report step of an AI interviewer. Code assembles the facts: the candidate's exact words, what they took back, what is unknown and what was never read. The model adds only a short summary and some inferences, and each has to cite evidence that still stands. One wrong citation rejects its whole part, and the facts stay available. A valid citation does not prove that a sentence is true, so the draft tells a person to compare. An end-to-end run goes from a job text to the draft and reports errors at each stage. So far it has run with scripted replies only, so I can say that the rules work, but not how good the drafts are."

## Review questions

1. Is it right that one wrong citation rejects the whole analysis?
2. Should possible personal remarks be marked, as now, or rejected like plain verdicts?
3. Is the layout clear enough for a reviewer, and is anything missing?
4. For the owner: please have a person review the expectations in both new datasets.

## Approval

Accepted by reviewer agent on 2026-12-24, under the owner's delegation. This is AI review, not user or human approval.
