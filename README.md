# Voice interviewer

An AI interviewer that runs an adaptive interview from an approved plan and produces an evidence-linked draft for human review. It does not make hiring decisions.

Planned modes: applicant screening, client-interview preparation and resume practice. Scores are unvalidated drafts until the evaluation work is done.

**Status:** project skeleton (V0-02), evaluation harness (V0-03), human labelling workflow (V0-04), the plan and session data models (V1-01), the text model adapter (V1-03), plan preparation from a job text (V1-02) and the text interviewer's next move (V1-04). Plan preparation and the interviewer have only been run with a scripted fake and a local stub, so nothing is known yet about their quality. The Azure adapter has only been tested against a local stub, never a real deployment. No person has labelled any case yet. It has no session store, command to hold an interview, speech provider, service or UI yet.

## Setup

Requires Python 3.12 or later.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

On macOS or Linux, activate with `source .venv/bin/activate`. To use or test the Azure adapter, install `".[dev,azure]"` instead.

## Test

```powershell
python -m pytest
```

Tests need no network access, credentials or model provider. They ignore model settings on your machine and fail if anything tries to connect to another machine. Without the `[azure]` extra, the Azure tests are skipped.

## Evaluate

```powershell
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject always-follow-up --report report.json
```

- Each case in [evals/interview-core.json](evals/interview-core.json) is a synthetic interview excerpt plus the expected next action (`record_evidence`, `follow_up`, `clarify` or `no_evidence`) and the candidate turns that support evidence.
- Each case comes out as `pass`, `fail` (wrong or malformed output, including `InvalidOutputError` from a model) or `error` (the subject raised any other exception or tried to exit, so the case says nothing about quality).
- Exit codes: 0 all passed, 1 any failure, 2 any error, broken setup or unwritable report.
- `always-follow-up` is a deliberately naive baseline and is expected to fail most cases. Use `--subject module:function` to evaluate any other callable.
- When you change cases, increase the dataset `version`.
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

## Interview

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

- Call it with an empty session to open the interview, then after each answer. It makes one model call and stores nothing. The caller adds the turns and evidence to the session.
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
- Models are immutable. Use `model_copy(update=...)` to change one; the result is validated.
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
- In tests, use `FakeModel(["reply", ModelTimeoutError])` from `voice_interviewer.model.fake`. Its results are labelled `fake`, and it rejects the same output types as Azure.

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
  model/interface.py     text model interface, results and errors
  model/fake.py          scripted fake for tests
  model/schema.py        JSON schema for structured output
  model/azure.py         Azure OpenAI adapter
  model/smoke.py         one-prompt connection check
  evals/dataset.py       evaluation dataset format and validation
  evals/run.py           evaluation runner and command line
  evals/plan_check.py    checks a prepared plan against a case
  evals/move_check.py    runs the interviewer on a case and checks its move
  evals/labels.py        labelling sheets, reviewer agreement and adjudication
docs/                    evaluation protocol
evals/                   versioned synthetic datasets
tests/                   automated tests
```

## Working rules

- **One ticket at a time.** Each ticket in the project backlog ends with a written review (problem, approach, tests and results, trade-offs, limitations). The next ticket starts only after a separate reviewer accepts it; the project owner delegated that approval to a reviewer agent on 2026-12-23. Accepting a ticket does not approve production use, real data or deployment.
- **Synthetic data only.** No real candidate, employee, client or resume data until the full processing path is approved.
- **Fake models in tests.** Code that depends on a model calls it through an adapter, and tests use a deterministic fake. Alongside the fake, a provider-neutral synthetic evaluation dataset is built so it can run against a real model once one is approved. Passing with the fake shows the code works; it says nothing about model quality.
- **No silent fallbacks.** Errors, missing evidence and uncertainty are reported, not hidden.
