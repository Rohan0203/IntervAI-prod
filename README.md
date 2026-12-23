# Voice interviewer

An AI interviewer that runs an adaptive interview from an approved plan and produces an evidence-linked draft for human review. It does not make hiring decisions.

Planned modes: applicant screening, client-interview preparation and resume practice. Scores are unvalidated drafts until the evaluation work is done.

**Status:** project skeleton (V0-02), evaluation harness (V0-03), human labelling workflow (V0-04) and the plan and session data models (V1-01). No person has labelled any case yet. It has no interview logic, model or speech provider, service or UI yet.

## Setup

Requires Python 3.12 or later.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

On macOS or Linux, activate with `source .venv/bin/activate`.

## Test

```powershell
python -m pytest
```

Tests need no network access, credentials or model provider.

## Evaluate

```powershell
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject always-follow-up --report report.json
```

- Each case in [evals/interview-core.json](evals/interview-core.json) is a synthetic interview excerpt plus the expected next action (`record_evidence`, `follow_up`, `clarify` or `no_evidence`) and the candidate turns that support evidence.
- Each case comes out as `pass`, `fail` (wrong or malformed output) or `error` (the subject raised an exception or tried to exit, so the case says nothing about quality).
- Exit codes: 0 all passed, 1 any failure, 2 any error, broken setup or unwritable report.
- `always-follow-up` is a deliberately naive baseline and is expected to fail most cases. Use `--subject module:function` to evaluate any other callable.
- When you change cases, increase the dataset `version`.
- Each dataset declares a `split`: `development` or `held_out`. The current cases are development cases.

### Label cases

People label cases independently, without seeing the expected answers. The [evaluation protocol](docs/evaluation-protocol.md) has the instructions, definitions and how to set a threshold later.

```powershell
python -m voice_interviewer.evals.labels sheet --dataset evals/interview-core.json --out reviewer-1.json
python -m voice_interviewer.evals.labels check --dataset evals/interview-core.json reviewer-1.json
python -m voice_interviewer.evals.labels compare --dataset evals/interview-core.json reviewer-1.json reviewer-2.json --write-adjudication adjudication.json
python -m voice_interviewer.evals.labels resolve --dataset evals/interview-core.json reviewer-1.json reviewer-2.json --adjudication adjudication.json
```

The coordinator runs these, not the reviewers, because they need the dataset file with the expected answers. If `compare` finds no disputes it writes no file, so leave `--adjudication` off `resolve`.

`compare` reports agreement and lists disagreements. `resolve` shows where the final labels differ from the dataset. Exit codes: 0 nothing left to do, 1 disagreements or differences remain, 2 invalid input or unwritable output.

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
- A `Session` needs an `ApprovedPlan`. Its evidence must cite candidate turns in the same session. A corrected claim stays, marked with the turn that superseded it.
- `Session.coverage()` gives `not_assessed`, `asked_no_evidence` or `evidence_found` for each competency. There is no score.
- Models are immutable. Use `model_copy(update=...)` to change one; the result is validated.
- Log `str(error)`, not `error.errors()`, which includes the rejected values.

## Configuration

Settings come from environment variables; see [.env.example](.env.example). Unknown values cause an error instead of falling back silently. Secrets never go in this repository or in `.env` files.

## Layout

```text
src/voice_interviewer/   application package
  config.py              settings loading and validation
  base.py                shared validation rules for the domain models
  plan.py                interview plan, source references and approval
  session.py             transcript, evidence and coverage
  evals/dataset.py       evaluation dataset format and validation
  evals/run.py           evaluation runner and command line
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
