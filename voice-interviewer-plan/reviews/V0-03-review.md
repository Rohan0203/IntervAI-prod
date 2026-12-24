# Ticket review: V0-03 - Synthetic scenario and evaluation contract

- **Status:** accepted by reviewer agent, 2026-12-23.
- **Prerequisites and scope:**
  - V0-01 and V0-02 were accepted on 2026-12-10.
  - Included: a versioned dataset format with a validator, five synthetic cases, an eval runner with pass/fail/error outcomes and run metadata, a command-line entry point, and a naive baseline subject.
  - Also included: `.gitattributes`, offered after V0-02 because of the line-ending warnings.
  - Excluded: interview logic, any model, human-review workflow (V0-04), and scoring rubrics.
  - The proposed backlog additions were approved on 2026-12-23 as M-01 to M-05. Each case records a `mode` with the three V0-01 values, so the format already covers them.

## Problem

Model output varies from run to run, so a single passing example proves little. Later tickets need a fixed, versioned set of cases with known expectations. They also need a runner that never confuses "the system was wrong" with "the run broke".

## Concepts

- **Examples and ground truth:** each case pairs an input (an interview excerpt) with what a good interviewer should do next and which candidate turns count as evidence. The expectations are AI-drafted judgments, not facts or human labels. V0-04 adds independent reviewers and a record of where they disagree.
- **Deterministic checks vs behavioral evaluation:**
  - The checks here are exact comparisons: same action, same set of cited turns.
  - They catch structural mistakes, such as citing a superseded claim or inventing evidence.
  - They cannot judge whether a follow-up question is *good*. That needs human or model-assisted review later.
- **Pass, fail and error are different:**
  - A *fail* means the subject answered wrongly or with malformed output, which is evidence about the subject.
  - An *error* means it raised an exception (for example a timeout) or tried to exit the program, which is evidence about the run, not the subject.
  - Mixing them would make an outage look like a quality drop, or a crash look like a pass ([workplan: measurement and gates](../README.md#measurement-and-gates)).
- **Reproducibility:** each report records the dataset name and version, subject, app version, Python version and timestamps. Changing a case means increasing the dataset version, so old and new results are never compared as if they came from the same test.

## Approach

- **Dataset** ([evals/interview-core.json](../../voice-interviewer/evals/interview-core.json), version 1):
  - Each case has `id`, `behavior`, `notes`, `input` and `expected`.
  - `input` holds `mode`, `competency` and `turns` (each with `id`, `speaker`, `text`).
  - `expected` holds `next_action` (one of `record_evidence`, `follow_up`, `clarify`, `no_evidence`) and `evidence_turns`.
- **Validation** ([dataset.py](../../voice-interviewer/src/voice_interviewer/evals/dataset.py)):
  - `load_dataset(path)` returns frozen dataclasses, or raises `DatasetError` listing **every** problem at once.
  - It rejects missing or empty fields, unknown modes, behaviors, actions or speakers, and duplicate case or turn ids.
  - It rejects evidence that points at a non-candidate turn, `record_evidence` without evidence, and any other action that cites evidence.
  - It rejects evidence ids that are not strings, repeated evidence ids, and files that are not UTF-8.
- **Separation from expectations:** the subject receives only `CaseInput`, never the expectations. This prevents a subject from accidentally reading the answer.
- **Runner** ([run.py](../../voice-interviewer/src/voice_interviewer/evals/run.py)):
  - `run(dataset, subject, subject_name)` calls the subject once per case.
  - `check(expected, output)` returns the reasons for any mismatch.
  - Exceptions and `sys.exit()` calls become `error` results, and the remaining cases still run. Ctrl+C still stops the run.
- **Command line:**
  - Run it with `python -m voice_interviewer.evals.run --dataset … --subject … [--report file]`.
  - `--subject` is a built-in name or `module:function`, so a future fake or real adapter plugs in without changing the harness.
  - Exit codes: 0 all passed, 1 any failure, 2 any error, broken setup (unreadable or invalid dataset, or a subject that can't be loaded) or unwritable report.
  - Characters the output encoding can't represent are printed as escapes. The JSON report keeps the original text.
- **Baseline:** `always-follow-up` is the only built-in subject. It is deliberately naive and is expected to fail. I chose not to ship an "oracle" that copies the expected answers, because a run that always passes could be mistaken for real evidence.

## Code walkthrough (reading order)

1. [evals/interview-core.json](../../voice-interviewer/evals/interview-core.json): the five cases. Each case's `notes` field explains what it is meant to test.
2. [dataset.py](../../voice-interviewer/src/voice_interviewer/evals/dataset.py): the data types at the top, then `load_dataset`, then the parsing helpers that collect problems instead of stopping at the first one.
3. [run.py](../../voice-interviewer/src/voice_interviewer/evals/run.py): `run`, then `check`, `load_subject` and `main`.
4. [test_dataset.py](../../voice-interviewer/tests/test_dataset.py) and [test_run.py](../../voice-interviewer/tests/test_run.py): the guaranteed behaviors.

## Tests and evaluations

Run on Windows 11 with Python 3.12.0 and pytest 9.2.0, using dataset `interview-core` version 1 with 5 cases.

- **Test first:** the new tests were written before the code and failed at collection because the module didn't exist. The first implementation reported **20 passed**.
- **Current result:** after rework round 1, `.venv/Scripts/python.exe -m pytest -q` reported **35 passed**: 3 existing, 13 dataset tests and 19 runner and command-line tests.
- **What the tests cover:**
  - The shipped dataset is valid and covers all five behaviors.
  - Validation reports multiple problems at once.
  - A correct subject passes.
  - Wrong actions or evidence fail with reasons.
  - Malformed output fails without crashing.
  - A subject exception becomes an error while the other cases still run.
  - The run metadata is present.
  - A subject can be imported by path.
  - The naive baseline exits 1.
  - A subject exception exits 2.
  - A missing dataset, an unloadable module and an unknown built-in subject each exit 2 with an `error:` message.
  - Each defect listed under [Rework round 1](#rework-round-1) has a test.
- **Manual run of the command line:**
  - `--subject always-follow-up` gave `{'pass': 1, 'fail': 4, 'error': 0}` and exit 1. It passed only `vague-answer-01`, as expected.
  - `--dataset evals/missing.json` gave `error: cannot read dataset …` and exit 2.
- **Offline:** no run calls a model or the network.
- **Secrets:** a pattern search of the source, tests, dataset, README and git settings files, repeated after the rework, found no matches.

**Gaps:**

- The expectations were written by one AI author. An AI reviewer agreed with all five, but no human has labelled them. Human review is V0-04.
- Five cases are enough for a structural check, not a measurement of quality.
- The report does not record the git commit.

### Rework round 1

An independent AI reviewer asked for changes. New tests reproduced all seven findings before any fix (13 failed, 22 passed). None of the findings was wrong.

| Finding | Before | Now |
| --- | --- | --- |
| Subject calls `sys.exit(0)`, when called or on import | Run ended with exit 0 and no results | Recorded as `error`, or reported as a load failure; exit 2 |
| Subject module has a syntax error or raises on import, or the spec is `:answer` | Traceback, exit 1 | `error: cannot load subject …`, exit 2 |
| Dataset file is not UTF-8 | Uncaught `UnicodeDecodeError` | `DatasetError`, exit 2 |
| Evidence id is not a string | An object or list raised `TypeError`; other types got a misleading message | Reported as a validation problem |
| Evidence id is repeated | Validated, but the case could never pass | Reported as a validation problem |
| Report path can't be written | Traceback, exit 1 | Results are printed, then `error: cannot write report …`, exit 2 |
| Emoji in model output with redirected Windows output | `UnicodeEncodeError`, no report written | Printed as an escape; report is written |

- **Added guards:** two further tests passed without a code change. They check that duplicate turn ids are reported and that Ctrl+C still stops the run.
- **Command-line check:** I ran each case except the two evidence-id ones through `python -m voice_interviewer.evals.run` with redirected output, using throwaway synthetic subjects. Each gave the result in the "Now" column. The emoji run exited 1 because the answer was wrong, which is correct.
- **What this proves:** error handling and control flow only. The dataset has not been run against a real model; that is blocked until one is approved.

## Alternatives and trade-offs

- **JSON vs YAML or JSONL:** JSON needs no dependency and is easy to validate. YAML is easier to read but adds a parser. JSONL suits very large datasets. Revisit if cases grow long or numerous.
- **Hand-written validation vs a schema library (pydantic or jsonschema):** about 100 lines of standard-library code and no dependency, at the cost of more code to maintain. Reconsider when V1-01 defines the real plan and evidence models, which may justify pydantic across the app.
- **Exact matching of cited turns:** this is strict. A subject that cites one extra relevant turn fails. That suits these single-answer cases. Richer cases may need "required" and "allowed" evidence sets.
- **Treating malformed output as a fail rather than an error:** a model that returns broken output has failed at its task, so it counts against the subject. Exceptions such as timeouts count as errors. The line could move once real adapters show which failures are infrastructure problems.
- **Eval code inside the package vs a separate tool:** keeping it in the package means it is installed with the app and imports the same types. The trade-off is that it ships with production code. That is acceptable at this size.

## Security, privacy and accessibility

- All case content is invented. There are no real people, companies or interviews.
- The harness makes no network calls.
- `report.json` is git-ignored so local results are not committed by accident.
- Accessibility does not apply yet because there is no UI.

## Limitations and follow-ups

- There is one case per behavior. Add more variety (other competencies, modes and phrasings) as V1 features arrive, following the model-testing rule: genuine cases are added alongside fake-model tests.
- The "next action plus evidence turns" contract is provisional. V1-01 may reshape the output, and changing it means a new dataset version.
- There is no human-review or adjudication step yet (V0-04), and no recorded git commit in reports.
- Reviewer suggestions left for later: printing the sample size explicitly, and the git commit in each report.
- `.gitattributes` makes git store line endings as LF. Files already committed were LF, so nothing is rewritten.

## Interview-ready explanation

"Before building any interviewer logic, I defined how it would be tested. Each synthetic case is a short interview excerpt with a written expectation (AI-drafted, not yet human-labelled): should the interviewer record evidence, ask a follow-up, clarify, or report a gap, and which answers support the evidence. A validator rejects malformed cases with every problem listed. The runner separates three outcomes: pass, fail (the system was wrong) and error (the run broke), so an outage never looks like a quality drop. The only built-in subject is a naive baseline that fails four of five cases, which shows the harness catches failures. Five synthetic cases check structure; they are not a quality measurement."

## Review questions

The answers below are **AI reviewer judgments, not human labelling**.

1. Is the output contract (one next action plus the supporting turns) the right first shape, knowing V1-01 may refine it?
   - **AI reviewer:** yes, it is suitable.
2. Do the five cases' expectations match your judgment? In particular, should the ambiguity case be `clarify` rather than `follow_up`?
   - **AI reviewer:** agreed with all five. `clarify` is right for ambiguity.
3. Should malformed model output count as a fail (current) or an error?
   - **AI reviewer:** keep it as a fail.
4. Should V0-03 be committed and pushed after approval?
   - **AI reviewer:** commit locally and do not push.

## Approval

Accepted by reviewer agent on 2026-12-23, under the owner's delegation. This is AI review, not user or human approval.
