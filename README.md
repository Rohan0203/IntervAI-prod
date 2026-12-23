# Voice interviewer

An AI interviewer that runs an adaptive interview from an approved plan and produces an evidence-linked draft for human review. It does not make hiring decisions.

Planned modes: applicant screening, client-interview preparation and resume practice. Scores are unvalidated drafts until the evaluation work is done.

**Status:** project skeleton (V0-02) and evaluation harness (V0-03). It has no interview logic, model or speech provider, service or UI yet.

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

## Configuration

Settings come from environment variables; see [.env.example](.env.example). Unknown values cause an error instead of falling back silently. Secrets never go in this repository or in `.env` files.

## Layout

```text
src/voice_interviewer/   application package
  config.py              settings loading and validation
  evals/dataset.py       evaluation dataset format and validation
  evals/run.py           evaluation runner and command line
evals/                   versioned synthetic datasets
tests/                   automated tests
```

## Working rules

- **One ticket at a time.** Each ticket in the project backlog ends with a written review (problem, approach, tests and results, trade-offs, limitations). The next ticket starts only after a separate reviewer accepts it; the project owner delegated that approval to a reviewer agent on 2026-12-23. Accepting a ticket does not approve production use, real data or deployment.
- **Synthetic data only.** No real candidate, employee, client or resume data until the full processing path is approved.
- **Fake models in tests.** Code that depends on a model calls it through an adapter, and tests use a deterministic fake. Alongside the fake, a provider-neutral synthetic evaluation dataset is built so it can run against a real model once one is approved. Passing with the fake shows the code works; it says nothing about model quality.
- **No silent fallbacks.** Errors, missing evidence and uncertainty are reported, not hidden.
