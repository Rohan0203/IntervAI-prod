# Voice interviewer

An AI interviewer that runs an adaptive interview from an approved plan and produces an evidence-linked draft for human review. It does not make hiring decisions.

Planned modes: applicant screening, client-interview preparation and resume practice. Scores are unvalidated drafts until the evaluation work is done.

**Status:** project skeleton (V0-02), evaluation harness (V0-03), human labelling workflow (V0-04), the plan and session data models (V1-01), the text model adapter (V1-03), plan preparation from a job text (V1-02), the text interviewer's next move (V1-04), the session store (V1-05), the draft report with an end-to-end run (V1-06), metrics for evaluation runs (V1-08), and commands to try it all in a terminal (V1-09). The commands keep plans and interviews as files for one person on one computer. Plan preparation, the interviewer and the draft have only been run with a scripted fake and a local stub, so nothing is known yet about their quality. The Azure adapter has only been tested against a local stub, never a real deployment. No person has labelled any case yet. It has no storage for a service, sign-in, speech provider or web UI yet.

**To try it, follow the [tester guide](docs/tester-guide.md).** It starts with an offline demo.

## Setup

Requires Python 3.12 or later.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

On macOS or Linux, activate with `source .venv/bin/activate`. To install the test tools and Azure support in one step, use `python -m pip install -r requirements.txt` instead. To use or test the Azure adapter, install `".[dev,azure]"` instead. The optional [local viewer](#look-at-runs-in-a-browser) needs `metrics` as well: `".[dev,azure,metrics]"`.

## Try it in a terminal

```powershell
python -m voice_interviewer plan docs/demo-job.txt --demo
```

| Command | Does |
| --- | --- |
| `check` | Checks the settings without calling the model. Never shows the key |
| `plan JOB_FILE [--demo] [--mode MODE]` | Prepares a plan, shows it and saves it unapproved |
| `approve PLAN` | Shows the plan and asks for a name and the word `approve` |
| `interview PLAN` | Holds an interview from an approved, unchanged plan |
| `resume INTERVIEW` | Goes on with one that was stopped, left or cut off |
| `report INTERVIEW` | Shows the draft and the metrics. Makes the draft the first time |
| `list` | Shows what is stored |

- `--demo` is given once. Whatever follows from a demo plan uses the script, is named `demo-...` and says `SCRIPTED DEMO`.
- Files are in `.voice-interviewer` in your home folder, or in `VOICE_INTERVIEWER_DATA_FOLDER`. They hold what was said.
- Exit codes: 0 done, 1 not done, such as a failed call or a plan that was not approved, 2 the command cannot be used like this.

## Test

```powershell
python -m pytest
```

Tests need no network access, credentials or model provider. They ignore model settings on your machine and fail if anything tries to connect to another machine. Without the `[azure]` extra, the Azure tests are skipped, and without `[metrics]` the tests that start MLflow.

## Evaluate

```powershell
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject always-follow-up --report report.json
```

- Each case in [evals/interview-core.json](evals/interview-core.json) is a synthetic interview excerpt plus the expected next action (`record_evidence`, `follow_up`, `clarify` or `no_evidence`) and the candidate turns that support evidence.
- Each case comes out as `pass`, `fail` (wrong or malformed output, including `InvalidOutputError` from a model) or `error` (the subject raised any other exception or tried to exit, so the case says nothing about quality).
- Exit codes: 0 all passed, 1 any failure, 2 any error, broken setup or unwritable report.
- `always-follow-up` is a deliberately naive baseline and is expected to fail most cases. Use `--subject module:function` to evaluate any other callable.
- When you change cases, increase the dataset `version`. Any edit to a dataset's cases, even a typo in `notes`, blocks the comparison with older runs.
- Each dataset declares a `split`: `development` or `held_out`. The current cases are development cases.

### Evaluate plan preparation

This calls the configured model once for each of the 12 cases and may cost money. Set it up first, as in [Check a real deployment](#check-a-real-deployment).

```powershell
python -m voice_interviewer.evals.run --dataset evals/plan-preparation.json --subject prepare-plan --report plan-report.json
```

- Each case in [evals/plan-preparation.json](evals/plan-preparation.json) is a synthetic job text. The behaviors are clear, ambiguous, conflicting and absent details, personal characteristics, and instructions hidden in the text.
- Expectations name passages of the job text, not wording: which must be assessed, flagged as unclear or raised as a concern, which are clear and must not be flagged, and which must never be assessed. An expected passage is only a few key words. An item's quotes count together if they include more than half of those words.
- An AI wrote the expectations, and no person has reviewed them yet. No real model has been run on them yet.
- The checks do not judge notes, and compare names with a few terms only. A person has to read both, especially for personal characteristics and hidden instructions.

### Evaluate the interviewer

This calls the configured model once for each case, or twice if a reply is invalid, and may cost money. Set it up first, as in [Check a real deployment](#check-a-real-deployment).

```powershell
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject interviewer --show-output
python -m voice_interviewer.evals.run --dataset evals/interview-moves.json --subject interviewer --show-output --report moves-report.json
```

- [evals/interview-moves.json](evals/interview-moves.json) has 19 synthetic interviews about several competencies. The behaviors include vague and unclear answers, corrections, gaps, questions about the score, instructions hidden in an answer, and requests to stop.
- Each case lists every acceptable decision: the action, which competency it is about, the evidence, corrected evidence, what is asked about next and whether the interview ends.
- **No check judges the words.** `--show-output` prints what the interviewer said and, under `READ FOR`, what a person should look for. A move can pass and still say something it should not.
- An AI wrote the expectations, and no person has reviewed them yet. No real model has been run on them yet.
- Reports leave out what was said. `--show-output` prints it to the console only.

### Evaluate the draft

This calls the configured model once for each of the 12 cases and may cost money. Set it up first, as in [Check a real deployment](#check-a-real-deployment).

```powershell
python -m voice_interviewer.evals.run --dataset evals/interview-drafts.json --subject draft-writer --show-output --report report.json
```

- Each case in [evals/interview-drafts.json](evals/interview-drafts.json) is a synthetic interview that has ended. The behaviors include corrections, withdrawn claims, gaps, missing and unread answers, unclear ownership, instructions hidden in an answer, and personal characteristics.
- The checks look at what the summary and inferences cite, and at a few phrases that show a specific mistake, such as "they lack". Some phrases count only in a statement that cites a certain answer. **The checks cannot tell what a sentence means**, so the same mistake in other words passes. A person has to read the output with `READ FOR` and `! CHECK`.
- An AI wrote the expectations, and no person has reviewed them yet. No real model has been run on them yet.

### Run everything from job text to draft

This works offline. Every model reply comes from a script, and the output says so.

```powershell
python -m voice_interviewer.evals.end_to_end --dataset evals/end-to-end.json --fake-replies evals/end-to-end-fake-replies.json --show-output --report report.json
```

To run the same cases with the configured model, replace `--fake-replies ...` with `--configured-model`. This may cost money: up to 40 calls for each of the 3 interviews, and one each for its plan and draft.

- Each case has a job text and a scripted candidate who answers by topic, so any interviewer can hold the interview.
- **No person approves these plans.** The approval names an `AUTOMATED APPROVER`, which the draft and the report repeat. Never use `approve_automatically` for a real interview.
- The report has the result of each stage (plan, approval, interview, draft, checks) for each case and in total, with errors, failed calls and prompt versions. It leaves out what was said. `--show-output` prints the plan, conversation and draft to the console.
- `--include-text` adds the same text to the report, so a person can read it later. Treat that file like a transcript, and do not commit or share it.
- A stage is `fail` if the model's output was unusable or wrong, and `error` if the call or the code failed. If the interview breaks off, the draft is still made from what was recorded.
- Exit codes are the same as for `evals.run`.
- With scripted replies, a pass shows that the parts work together. It says nothing about a model.

### Measure a run

Every evaluation run ends with its metrics, and `--report` saves them. End the file name in `-report.json`, so that git ignores it.

```powershell
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject interviewer --report first-report.json
```

| Metric | Meaning |
| --- | --- |
| Accuracy | Passed / judged cases, where judged means passed or failed. **An error counts as neither**, and is shown next to it. In the file it is `pass_rate` |
| 95% interval | Where the true rate may be. With 5 cases it is very wide. It is a Wilson interval and covers chance only, not whether the cases are typical |
| By behavior and stage | The same counts for each behavior and, in the end-to-end run, for each stage |
| Latency | Seconds for a whole call, with its retries. p50 is the middle value. p95 is the value that 95% of the calls do not exceed; with fewer than 20 calls it is simply the slowest one. Failed calls are separate |
| Attempts and retries | Requests sent, and those after the first of each call |
| Tokens | Totals, and how many calls did not report them. A missing count is never taken as zero. Failed calls often report none but may still be billed |
| Errors | Failed calls by type. A reply that a check refused counts as `InvalidOutputError` |

- Accuracy means that the checks passed. It does not show that the words are good, so read the output too.
- There is no cost, because prices are not known here. Multiply the tokens by your price.
- The report also names the dataset version, model, reported model, prompt versions, settings, application version and git commit, and says if the code had uncommitted changes.
- **A scripted or local run is labelled and never gets an accuracy.** A subject given as `module:function` shows calls as not recorded, because the application cannot see them.
- Metrics hold no prompt, job text, answer, draft, key or endpoint address. The `reasons` in the report are for finding out why a case failed and can quote a wrong value or an error message.
- `summarize_calls(record.calls)` in `voice_interviewer.metrics` gives the same call figures for an interview.

### Compare runs

This needs no extra package. To compare two deployments, run the same dataset once with each and save two reports.

```powershell
$env:VOICE_INTERVIEWER_MODEL_DEPLOYMENT = "<other deployment>"
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject interviewer --report second-report.json
python -m voice_interviewer.evals.compare first-report.json second-report.json
```

- Read the lines with `!` first. They say if a run was scripted, if more than one thing differs, if the sample is small and if the accuracy intervals overlap.
- It lists the cases that came out differently. With few cases, that tells you more than the percentages.
- Reports of different datasets, dataset versions or cases are refused with exit code 2, also if a case was edited without raising the version. A report from before this was recorded gets a warning instead.
- It never says which run is better. The same model can give different results twice, so repeat a run before you rely on a small difference.

### Look at runs in a browser

[MLflow](https://mlflow.org) shows the same figures as tables and charts. It is optional and large: about 80 packages, 700 MB and 28,000 files.

```powershell
python -m pip install -e ".[dev,azure,metrics]"
python -m voice_interviewer.evals.viewer add first-report.json second-report.json
python -m voice_interviewer.evals.viewer serve
```

Open http://127.0.0.1:5000. The first start can take a minute. Press Ctrl+C to stop.

- In MLflow, choose **Experiments**, then the one for your dataset. Select two runs and choose **Compare**.
- Only figures and names are copied, also from a report made with `--include-text`. They are in `.metrics/`, which git ignores. Delete that folder to start again.
- Start it only with this command. It switches off MLflow's own usage reports, listens on this machine only, and does not pass your model key to the server.
- MLflow has more features, such as an assistant that can call a model. Do not turn them on.
- Each run is added once, by the run id in its report. A report without an id is refused, because it could be mistaken for another run. `compare` still reads it.
- If the store is damaged or belongs to another program, both commands stop with exit code 2 and leave the file as it is.
- **What the page requests in your browser has not been checked.** The checks cover the commands and the server. To see it yourself, open the browser's developer tools and look at **Network**.
- Each dataset version has its own experiment, and so do scripted and local runs. A figure that is not known is missing there, and MLflow does not say why. `compare` does.

### Label cases

People label cases independently, without seeing the expected answers. The [evaluation protocol](docs/evaluation-protocol.md) has the instructions, definitions and how to set a threshold later.

```powershell
python -m voice_interviewer.evals.labels sheet --dataset evals/interview-core.json --out reviewer-1.json
python -m voice_interviewer.evals.labels check --dataset evals/interview-core.json reviewer-1.json
python -m voice_interviewer.evals.labels compare --dataset evals/interview-core.json reviewer-1.json reviewer-2.json --write-adjudication adjudication.json
python -m voice_interviewer.evals.labels resolve --dataset evals/interview-core.json reviewer-1.json reviewer-2.json --adjudication adjudication.json
```

This works for `interview-core.json` only, not for the other datasets. The coordinator runs these, not the reviewers, because they need the dataset file with the expected answers. If `compare` finds no disputes it writes no file, so leave `--adjudication` off `resolve`.

`compare` reports agreement and lists disagreements. `resolve` shows where the final labels differ from the dataset. Exit codes: 0 nothing left to do, 1 disagreements or differences remain, 2 invalid input or unwritable output.

## Prepare a plan

```python
from datetime import UTC, datetime
from voice_interviewer.planning import prepare_plan, render_plan

proposal = prepare_plan(job_text, "screening", model)  # one call; model comes from create_model, see "Text model"
print(render_plan(proposal.plan))                      # read all of it before approving
approved = proposal.plan.approve(approved_by="reviewer-1", approved_at=datetime.now(UTC))
```

- The model suggests the role, competencies, other requirements and concerns. The code sets the id, version, mode and source text, and checks that every quote is exact text of the job text.
- If any part is invalid, such as an inexact quote or a repeated name, the whole plan is rejected with `InvalidOutputError`, which names the problem. Nothing is dropped, repaired or retried.
- Blank job text or an unknown mode raises `ValueError` before any call. Other failures raise a `ModelError`.
- `render_plan` lists ambiguous, conflicting and absent items and concerns first, and the source lines that no item quotes last. An item that quotes the whole text empties that last list, so look for overlong quotes too.
- `proposal.prompt_version` and `proposal.call` say how the plan was made. They are not part of what is approved.
- A job text can contain instructions aimed at the model. The prompt tells it not to follow them, but that is not a guarantee. The person who approves the plan is the final check.

## Hold an interview

```python
from voice_interviewer.conduct import close_session, create_session, resume_session, take_step
from voice_interviewer.store import InMemorySessionStore

store = InMemorySessionStore()
record = create_session(store, "user-1", approved)        # approved is an ApprovedPlan
who = {"user_id": "user-1", "session_id": record.session.id}

result = take_step(store, model, **who, request_id="r1")  # opens the interview
result.turn.text                                          # what the interviewer says
result = take_step(store, model, **who, request_id="r2", answer="I fixed a slow query.")
result.record.ended                                       # True once the interview is over
```

- **Each answer needs a new `request_id`.** Sending the same request again returns the stored reply. The same id with a different answer raises `RequestMismatchError`.
- **If the model fails,** `take_step` raises the `ModelError`. The answer is kept and only the calls are added. Send the same request again to continue, which helps with a passing problem such as a timeout. `record.waiting()` names the request that has no reply yet. Until it has one, another answer raises `SessionStateError`.
- **If an answer can never get a reply,** for example because the provider's content filter always blocks it (`ContentFilterError`), sending it again does not help, and a rephrased answer is refused. Call `skip_answer(store, user_id, session_id)`: without a model call, the interviewer says that it could not read the answer and asks for other words or another topic. The answer is kept, listed in `record.unread_answers()`, never sent again and never judged.
- **Limits** are given once, with `create_session(..., limits=Limits(...))`. They are stored in `record.limits` and cannot change.
- **Ownership:** every operation takes the acting user's id. A session that belongs to someone else raises the same `SessionNotFoundError` as one that does not exist. This is not a sign-in: the code trusts the id it is given.
- **Two requests at once:** no lock is held during a model call. If the same request is running twice, both call the model, one reply is stored, both callers get it, and both calls are counted.

| Status | Meaning | Can be resumed |
| --- | --- | --- |
| `created` | Waiting for the first question | |
| `in_progress` | The first question was asked | |
| `finished` | See `record.end_reason` | Only after `candidate_stopped` |
| `abandoned` | The candidate went away. Set with `close_session` | Yes |
| `failed` | It could not go on. Set with `close_session` | Yes |

- `close_session(store, user_id, session_id, how)` takes `candidate_stopped`, `abandoned` or `failed`. An ended session takes no turns or evidence until `resume_session`, which is recorded in `record.history`. The session goes back to the status it had: `in_progress`, or `created` if no question was asked yet.
- **Time** runs from the first question until the interview ends. The candidate's silences, model calls and failures count, because the application cannot tell why it is quiet. The time between an end and a resume does not count. To pause the clock, close the session as `abandoned` and resume it.

What the record adds to the transcript and evidence:

```python
record = store.load("user-1", record.session.id)
record.session.coverage()  # not_assessed, asked_no_evidence or evidence_found
record.gaps()              # {"kubernetes": "t10"}: left because the candidate had nothing to offer, and the answer
record.unread_answers()    # ("t16",): answers no model has read, so a withdrawal in them was not applied
record.steps               # each answer, its reply and how the interviewer judged the answer
record.calls               # for metrics: prompt version, deployment, latency, attempts, tokens and error type
record.history             # each status, with its time and end reason
```

- A competency that is `asked_no_evidence` and not in `gaps()` was not answered, or got an answer that settled nothing. A gap is the interviewer's reading, not a finding.
- `calls` holds nothing that was sent or said.
- The plan, turns, evidence and calls already recorded cannot be replaced. Evidence can only be marked as corrected, once.

## Write the draft

```python
from voice_interviewer.draft import prepare_draft, render_draft

draft = prepare_draft(record, model)  # record is a SessionRecord that has ended; one model call
print(render_draft(draft))            # the text a person reviews
draft.analysis                        # Analysis, or NoAnalysis with the reason
```

- **Code assembles the facts** from the record: coverage, evidence with the candidate's exact words, corrected or withdrawn claims, gaps, answers that were never read, how the interview ended, and what the plan left unclear. The claims themselves were worded by the model that held the interview.
- **The model adds only** a short summary and some inferences. Each must cite current evidence or the candidate's answers, and an inference must cite current evidence for its competency. One citation that is invented, withdrawn or of an unread answer rejects the whole analysis.
- **A valid citation does not show that the text is true.** A person must compare each claim, summary point and inference with the candidate's words. The draft says so.
- If the call fails or its reply is rejected, the draft has all the facts and says `NO AI SUMMARY AND NO INFERENCES` with the reason. Call `prepare_draft` again to try again. If no answer was read, no model is called.
- The draft starts with `CHECK THESE FIRST`: marked items, a missing summary, a last question without an answer, answers that were not read and what the plan left unclear.
- `! CHECK` marks what code can doubt, such as a citation of a corrected answer or a word about the person. No mark does not mean that an item is right.
- There is no score or recommendation. A sentence that is plainly a decision or rating about the candidate, such as "We should hire them", rejects the analysis. Wording that could also be about the work, such as "a good candidate for partitioning", is kept and marked. Other wordings get through unmarked.
- A gap is something unknown, not a finding. The plan's concerns are left out, because they are not about the candidate.
- An interview that has not ended raises `SessionStateError`.
- The draft contains what the candidate said. Treat it like the transcript.

## The interviewer's next move

`take_step` calls this for you. Use it directly only for a move that should not be stored.

```python
from voice_interviewer.interviewer import Limits, Progress, next_move

move = next_move(session, Progress(elapsed_seconds=300, model_calls=6), model, Limits())
move.text                # what to say
move.action              # record_evidence, follow_up, clarify, no_evidence or None
move.competency_id       # the competency the action is about
move.asks_about          # the competency the new question is about, or None if the interview ends
move.evidence            # proposed new evidence, citing candidate turns
move.corrected_evidence  # existing evidence that the candidate corrected or withdrew
move.end_reason          # None while the interview goes on
```

- Call it with an empty session to open the interview, then after each answer. It makes one model call and stores nothing.
- The application, not the model, says that it is an AI interviewer and that a person reviews the result. It also checks that competencies exist, that evidence cites real candidate turns, and that no topic was left out before the interview counts as complete.
- `end_reason` is `all_covered`, `candidate_stopped`, `time_limit`, `call_limit` or `context_limit`. A limit ends the interview politely without a model call. Coverage stays as it was, and **the candidate's last answer has not been read for evidence**. If that answer withdraws an earlier claim, the claim's evidence stays active and coverage still says `evidence_found`.
- An invalid move raises `InvalidOutputError`. Before that, the model gets one chance to correct it. `move.calls` and `move.rejections` report this. After a failure, `error.earlier_calls` and `error.metadata` cover every call. The session is unchanged, so you can try again.
- The model gets the mode, role, competency names, conversation and current evidence. It never gets the job text, the plan's notes or its concerns. The role is also spoken to the candidate. Nothing checks the text of the role or competency names, so the person who approves the plan must.
- The prompt tells the model not to obey candidates' instructions, ask about personal characteristics or give scores. The application cannot check this in the words.

| Setting in `Limits` | Default | Meaning |
| --- | --- | --- |
| `max_seconds` | 2700 (45 minutes) | Length of the interview, measured by the caller |
| `max_model_calls` | 150 | Calls in one interview, including corrections and failed calls |
| `max_context_chars` | 100,000 | Size of one request. No turn is ever dropped to fit |
| `max_corrections` | 1 | Second chances for an invalid move. 0 turns them off |
| `max_answer_chars` | 10,000 | A longer answer is kept but not read, and the interviewer asks for a shorter one |

The defaults are starting points, not measured values. The time must be a finite number and the others whole numbers, so a limit cannot be switched off with infinity.

## Plan and session models

```python
from datetime import UTC, datetime
from voice_interviewer.plan import InterviewPlan, require_approved

plan = InterviewPlan.model_validate_json(data)      # str or bytes; raises pydantic.ValidationError
approved = plan.approve(approved_by="reviewer-1", approved_at=datetime.now(UTC))
require_approved(approved)                          # raises PlanNotApprovedError for anything unapproved
next_version = approved.plan.revise(role="Platform engineer")  # version + 1, unreviewed
```

- An `InterviewPlan` is always unreviewed. Approval gives an `ApprovedPlan`, which is valid only for that exact content.
- Each requirement is `stated`, `ambiguous`, `conflicting` or `absent`, and its quotes must be exact text of a supplied source.
- `concerns` are passages that must not be assessed, such as a personal characteristic. They are for the reviewer, not the interviewer.
- A `Session` needs an `ApprovedPlan`. Its evidence must cite candidate turns in the same session. A corrected claim stays, marked with the turn that superseded it.
- `Session.coverage()` gives `not_assessed`, `asked_no_evidence` or `evidence_found` for each competency. There is no score.
- Models are immutable. Use `model_copy(update=...)` to change one; the result is validated. Pydantic's old `copy()` skips validation, so it raises `TypeError`.
- Log `str(error)`, not `error.errors()`, which includes the rejected values.

## Text model

```python
import os
from voice_interviewer.config import load_model_settings
from voice_interviewer.model.interface import Message, ModelError, create_model

model = create_model(load_model_settings(os.environ))      # raises ConfigError
messages = [Message(role="user", content="Synthetic question?")]
reply = model.generate(messages)                           # reply.content is a str
reply = model.generate(messages, SomePydanticModel)        # reply.content is a validated SomePydanticModel
```

- `reply.metadata` has the provider, deployment, latency, attempts and token usage. A count the provider did not report is `None`, not zero.
- A failed call raises one `ModelError` type: `ModelAuthenticationError`, `ModelTimeoutError`, `ModelRateLimitError`, `ModelProviderError`, `ModelRefusalError`, `ContentFilterError`, `TruncatedOutputError` or `InvalidOutputError`. Each has `metadata` too.
- The timeout covers the whole call, including retries. There are no retries unless you set a limit.
- Structured output cannot use open dictionaries, fixed-length tuples, `Any`, or a list or union as the top level; these raise `TypeError` before anything is sent.
- In tests, use `FakeModel(["reply", ModelTimeoutError])` from `voice_interviewer.model.fake`. Its results are labelled `fake`, and it rejects the same output types as Azure. `FakeCall("reply", Usage(input_tokens=20), latency_seconds=1.5, attempts=2)` also sets what the call is said to have used.

### Check a real deployment

This sends one fixed synthetic sentence to the configured provider and may cost a few tokens. Only run it once you are authorized to use that provider.

```powershell
python -m pip install -e ".[azure]"
$env:VOICE_INTERVIEWER_MODEL_PROVIDER = "azure"
$env:VOICE_INTERVIEWER_MODEL_ENDPOINT = "https://<resource>.openai.azure.com"
$env:VOICE_INTERVIEWER_MODEL_DEPLOYMENT = "<deployment name>"
$env:VOICE_INTERVIEWER_MODEL_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "API key" -AsSecureString)).Password
python -m voice_interviewer.model.smoke
python -m voice_interviewer.model.smoke --structured
```

`Read-Host` keeps the key out of your command history. Exit codes: 0 the model replied, 1 the call failed, 2 invalid configuration.

## Configuration

Settings come from environment variables; see [.env.example](.env.example). Unknown values cause an error instead of falling back silently. Secrets never go in this repository or in `.env` files. The model API key is read only from `VOICE_INTERVIEWER_MODEL_API_KEY`.

## Layout

```text
src/voice_interviewer/   application package
  config.py              settings loading and validation
  base.py                shared validation rules for the domain models
  plan.py                interview plan, source references and approval
  planning.py            plan preparation from a job text, and the review text
  session.py             transcript, evidence and coverage
  interviewer.py         the interviewer's next move, its rules and limits
  record.py              what is kept about a session, its lifecycle and what may change
  store.py               session store interface and the in-memory store
  conduct.py             create a session, take a step, skip an answer, close and resume
  cli.py                 the commands of `python -m voice_interviewer`
  terminal.py            holds an interview in a terminal
  files.py               plans, interviews and drafts as files on this computer
  demo.py                scripted replies for the demo
  draft.py               the draft report: facts, checked analysis and the review text
  metrics.py             summary of model calls: failures, latency and tokens
  model/interface.py     text model interface, results and errors
  model/fake.py          scripted fake for tests
  model/schema.py        JSON schema for structured output
  model/azure.py         Azure OpenAI adapter
  model/smoke.py         one-prompt connection check
  evals/dataset.py       evaluation dataset format and validation
  evals/run.py           evaluation runner and command line
  evals/plan_check.py    checks a prepared plan against a case
  evals/move_check.py    runs the interviewer on a case and checks its move
  evals/draft_check.py   checks a draft's analysis against a case
  evals/end_to_end.py    runs synthetic cases from job text to draft
  evals/report.py        metrics of a run, what it was made with, and saved reports
  evals/compare.py       compares saved reports
  evals/viewer.py        shows saved reports in MLflow, on this machine only
  evals/labels.py        labelling sheets, reviewer agreement and adjudication
docs/                    tester guide, demo job text and evaluation protocol
evals/                   versioned synthetic datasets
tests/                   automated tests
```

## Working rules

- **One ticket at a time.** Each ticket in the project backlog ends with a written review (problem, approach, tests and results, trade-offs, limitations). The next ticket starts only after a separate reviewer accepts it; the project owner delegated that approval to a reviewer agent on 2026-12-23. Accepting a ticket does not approve production use, real data or deployment.
- **Synthetic data only.** No real candidate, employee, client or resume data until the full processing path is approved.
- **Fake models in tests.** Code that depends on a model calls it through an adapter, and tests use a deterministic fake. Alongside the fake, a provider-neutral synthetic evaluation dataset is built so it can run against a real model once one is approved. Passing with the fake shows the code works; it says nothing about model quality.
- **No silent fallbacks.** Errors, missing evidence and uncertainty are reported, not hidden.
