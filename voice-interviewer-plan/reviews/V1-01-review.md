# Ticket review: V1-01 - Interview plan and evidence data model

- **Status:** accepted by reviewer agent, 2026-12-23.
- **Prerequisites and scope:**
  - V0-02 and V0-03 are accepted.
  - Included: validated models for a versioned plan, its requirements and source quotes, approval, a session transcript, evidence, and coverage of each competency.
  - Excluded: creating plans from a job description (V1-02), model calls (V1-03), asking questions (V1-04), session lifecycle and storage (V1-05), and draft reports (V1-06).

## Problem

The interviewer needs to know what to assess, where each requirement came from, and whether a person approved it. The report needs to show which candidate words support each claim. If these rules live only in prompts or comments, an unreviewed plan or an invented reference can slip through.

## Concepts

- **Domain model:** code types that describe the interview itself, separate from any model provider or screen.
- **Invariant:** a rule that is always true. It is checked whenever an object is created, loaded or copied with changes.
- **Provenance:** where a claim came from. A plan points to exact source text; evidence points to candidate turns.
- **Digest:** a short fingerprint of content. Any change to the content gives a different fingerprint.

## Approach

**Plan** ([plan.py](../../voice-interviewer/src/voice_interviewer/plan.py))

- A plan holds its source text, so every quote can be checked against it in code.
- Each requirement has an explicit status:

| Status | Source quotes | Note |
| --- | --- | --- |
| `stated` | At least 1 | Optional |
| `ambiguous` | At least 1 | Required |
| `conflicting` | At least 2 | Required |
| `absent` | None allowed | Required |

- `competencies` are assessed. `other_requirements` holds facts such as seniority that may be missing or conflicting but are not assessed.
- An `InterviewPlan` is always unreviewed. `approve` returns a different type, `ApprovedPlan`, which records who, when and a digest of the exact plan, including its source text and version.
- An edit to a stored approved plan makes it fail to load. `revise` returns the next version, unreviewed.
- `require_approved` refuses anything that is not an `ApprovedPlan`, and checks the digest again.
- Approval does not clear flags: an ambiguous requirement stays ambiguous.

**Session** ([session.py](../../voice-interviewer/src/voice_interviewer/session.py))

- A session cannot be created without an approved plan.
- Evidence names its session, a planned competency and one or more candidate turns. The session id is stored because `t1` exists in every session, so a turn id alone would not catch a mix-up.
- A corrected or withdrawn claim stays in the record with `superseded_by_turn`, the later candidate turn that changed it. This also covers a claim that is withdrawn and not replaced.
- `coverage()` works out `not_assessed`, `asked_no_evidence` or `evidence_found` from the turns and evidence. It is not stored, so it cannot disagree with them.
- There is no score, question count or question-type quota.

**Shared rules** ([base.py](../../voice-interviewer/src/voice_interviewer/base.py))

- Models are immutable and reject unknown fields, wrong types and missing fields. Even "none" must be written out.
- Error text names the field and problem without the value. Ids are at most 64 characters with no spaces, so naming an id cannot leak a conversation.

## Code walkthrough (reading order)

1. [plan.py](../../voice-interviewer/src/voice_interviewer/plan.py): `Requirement`, `InterviewPlan`, `ApprovedPlan`, `require_approved`.
2. [session.py](../../voice-interviewer/src/voice_interviewer/session.py): `Evidence`, `Session`, `coverage`.
3. [base.py](../../voice-interviewer/src/voice_interviewer/base.py): `DomainModel`. Pydantic's own `model_copy` skips validation, so it is replaced with one that validates.
4. [synthetic.py](../../voice-interviewer/tests/synthetic.py): an invented plan and session showing every status.
5. [test_plan.py](../../voice-interviewer/tests/test_plan.py) and [test_session.py](../../voice-interviewer/tests/test_session.py).

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12, pytest 9.2.0 and pydantic 2.14.4.

- **Test first:** before the code existed, both new test files failed to import.
- **Current result:** `.venv/Scripts/python.exe -m pytest -q` reported **203 passed** (108 before this ticket, 95 new).
- **Round trip:** a synthetic plan, approved plan and session each come back from JSON equal to the original.
- **Bad input:** non-UTF-8 bytes, empty input, wrong JSON types, 100,000 nested brackets, a 10,000-digit number and a broken Unicode character all give a validation error, not a crash.
- **Do the tests catch defects?** In temporary copies I put in 18 defects one at a time, such as skipping the digest check or accepting evidence from another session. The first run missed one: turning off rechecking of nested objects. I added a test, and the second run caught all 18. The unchanged copy passed.
- **One-off checks by script:** the README example runs. Windows line endings and emoji survive a round trip with the same digest. A session with 400 turns and 200 evidence items took about 0.03 seconds to build.
- **Existing baseline:** `always-follow-up` still gives 1 pass, 4 fail, 0 error and exit 1, as expected.
- **Secrets:** a pattern search of source, tests, README and `pyproject.toml` found no matches.

**Not done:** no evaluation cases were added, because nothing here depends on model output. These tests say nothing about model quality. No real model was called.

## Alternatives and trade-offs

- **New dependency, `pydantic==2.14.4`:** it gives strict parsing, clear errors and JSON schemas, which V1-03 needs. Writing this by hand would repeat the long parsing code in the dataset module. It brings in four supporting packages, one of them compiled (`pydantic_core`). The dataset code was not moved to it.
- **Separate approved type vs a status field:** a status field can be ignored or set by mistake. A separate type makes the caller deal with approval. The cost is one extra level, `approved_plan.plan`.
- **Source text inside the plan:** this makes the plan larger, but it can be checked on its own and approval covers the text the reviewer saw.
- **Quote vs character position:** models are poor at counting positions, and a quote is easy for people to check. If a quote appears twice, the reference does not say which one.
- **No defaults:** callers write more, but forgetting a field is an error.
- **Mode and speaker names** are imported from the evaluation dataset module, so there is one list. Application code therefore imports from `evals`; moving the lists later would be a small change.

## Security, privacy and accessibility

- All content is synthetic, and there are no network calls at run time.
- The digest catches edits, not forgery. Someone who can write the stored file can also write a matching digest. `approved_by` is recorded text, not a verified identity. Both need the authorization work in V3-01.
- The digest covers the plan only. The approver's name and the approval time are outside it, so changing them does not make the approval invalid (noted during V1-05).
- Pydantic's `error.errors()` includes rejected values. Log `str(error)` instead; the README says so. An unexpected field's name does appear in the error text.

## Limitations and follow-ups

- An exact quote proves the text exists, not that it supports the requirement. A very short quote also passes. Judging this is the reviewer's job in V1-02.
- In the same way, a valid turn reference does not prove that a claim is fair.
- `asked_no_evidence` means only that a question was put. The candidate may not have answered yet, so V1-06 must not word it as a negative finding.
- Whether a turn asked about a competency depends on what the interviewer records in `asks_about` (V1-04).
- Adding a field to the plan later changes every digest, so stored approvals would need renewing. That is safe but needs planning before V3-02.
- Session lifecycle states and duplicate-write handling are left to V1-05.

## Interview-ready explanation

"I made the important rules part of the data types. A plan quotes its sources exactly, and code checks each quote. Approval produces a different type tied to a fingerprint of the content, so editing a plan removes its approval, and a session cannot start without one. Evidence must cite the candidate's own turns, corrected claims stay visible, and 'not asked' is kept apart from 'asked but nothing found'. This proves that references are valid, not that the judgement is right. That still needs human review."

## Review questions

1. Is a separate `ApprovedPlan` type clearer than a status field?
2. Is it right that a plan with ambiguous or conflicting requirements can be approved, with the flags kept?
3. Is working out coverage from the transcript better than storing it?

## Approval

Accepted by reviewer agent on 2026-12-23, under the owner's delegation. This is AI review, not user or human approval.
