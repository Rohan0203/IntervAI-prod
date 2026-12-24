# Ticket review: V0-04 - Human evaluation and target-setting protocol

- **Status:** accepted by reviewer agent, 2026-12-23.
- **Prerequisites and scope:**
  - V0-01 and V0-03 are accepted.
  - Included: a written protocol, a labelling and adjudication file format, a command that supports the workflow, and a development/held-out marker on datasets.
  - Excluded: actual human labels, held-out cases, a model baseline, numeric targets, and rubrics for question wording or draft reports.

## Problem

The five expected answers were drafted by an AI. A model score against them would only show agreement with that draft. People need a way to label the same cases without seeing the answers, show where they disagree, and settle it on the record. We also need rules that stop anyone inventing a target or claiming fairness from a handful of cases.

## Concepts

- **Inter-rater agreement:** if two people often disagree, the cases or instructions are unclear, and a model score against them means little. Raw agreement counts matches. Cohen's kappa removes the matches expected by chance.
- **When kappa is undefined:** if both reviewers give every case the same single label, chance agreement is already 100%, so the formula divides by zero. The command says "undefined" rather than printing 0 or 1.
- **Confidence interval:** a range that shows how uncertain a percentage is. Five matches out of five still gives a 95% interval of about 57% to 100%.
- **Held-out test:** cases the developers have never seen. They show whether improvements carry over to new cases.
- **Limits of AI judges:** a model judge can prefer long text or output like its own. It must be compared with human labels before anyone relies on it.

## Approach

- **Protocol** ([evaluation-protocol.md](../../voice-interviewer/docs/evaluation-protocol.md)): roles, label definitions, commands, reading the figures, held-out cases, scenario coverage, baseline, threshold procedure, outside expertise and owner actions.
- **Command** ([labels.py](../../voice-interviewer/src/voice_interviewer/evals/labels.py)), standard library only:

| Command | Does |
| --- | --- |
| `sheet` | Writes a blank sheet without answers |
| `check` | Validates one completed file and lists every problem |
| `compare` | Prints agreement and disagreements, and can write an adjudication file |
| `resolve` | Compares final labels with the dataset's expected answers |

- **Blind sheets:** existing case ids such as `vague-answer-01` give the answer away. Sheets use a neutral hashed id and are sorted by it. Case ids, behaviors, notes and expected answers are left out. Only `resolve` shows them. The id prevents accidental hints; it is not a security control.
- **Uncertainty:** reviewers can answer `unsure` with a reason. Those cases are left out of the agreement figures, counted beside them, and always sent to adjudication.
- **Honest labels:** every file states whether its author is `human`, `ai` or `synthetic`. Output carries a caution unless all files are human. This is self-declared, not verified.
- **Stale or edited files:** labels are rejected if the dataset version or a conversation has changed. Adjudication is rejected if the labels under it have changed.
- **Split:** each dataset file now requires `split`: `development` or `held_out`. Because the format changed, `interview-core` is now version 2. Its cases are unchanged and marked development. Run reports also record the split.
- **Exit codes:** 0 nothing left to do, 1 disagreements or differences remain, 2 invalid input or unwritable output, with `error:` on stderr.

## Code walkthrough (reading order)

1. [evaluation-protocol.md](../../voice-interviewer/docs/evaluation-protocol.md): the workflow the code supports.
2. [labels.py](../../voice-interviewer/src/voice_interviewer/evals/labels.py): `blank_sheet`, `_load_filled` (compares a file with a freshly generated sheet), `disputes`, `cohens_kappa`, `agreement_lines`, then the four commands.
3. [dataset.py](../../voice-interviewer/src/voice_interviewer/evals/dataset.py): the `split` field. The evidence checks moved into `check_evidence` so that datasets and labels follow the same rules.
4. [test_labels.py](../../voice-interviewer/tests/test_labels.py): the guaranteed behaviors.

## Tests and evaluations

Run on Windows 11 with Python 3.12.0 and pytest 9.2.0, using `interview-core` version 2 (5 cases).

- **Test first:** before the code existed, `test_labels.py` failed to import and 8 of the 39 dataset and runner tests failed on the missing split.
- **Extra crash cases:** very deeply nested JSON and a 10,000-digit number both crashed the label and dataset loaders. Four tests failed (95 passed), then passed after the fix.
- **Current result:** `.venv/Scripts/python.exe -m pytest -q` reported **108 passed** after rework round 1 (99 before it).
- **Statistics:** kappa is checked against a hand-calculated example (0.4), its limits (1, 0, -1) and undefined cases. The interval is checked for 5 of 10 and 5 of 5.
- **Input and output errors:** tests cover non-UTF-8 files, wrong JSON types, duplicate, unknown and missing items, unwritable outputs, refusing to overwrite, and emoji on a cp1252 console.
- **Command-line run with invented label files:** `sheet` exited 0, and 2 when the file existed. `check` on the blank sheet reported its empty fields. `compare` with redirected output exited 1, reporting 3 of 4 agreed, kappa 0.00, 1 unsure and 2 to adjudicate. `resolve` exited 2 without adjudication and 1 with it.
- **Version change, checked by script:** `resolve` rejected labels for an older version, accepted them once their version was updated, and rejected them again when a conversation changed.
- **Existing baseline:** `always-follow-up` still gives 1 pass, 4 fail, 0 error and exit 1.
- **Secrets:** a pattern search of source, tests, dataset, docs and README found no matches.

**Not done:**

- **No human has labelled anything.** All label files used here were invented, and they show only that the command works. Whether people can follow the instructions is untested until the owner tries them.
- No held-out cases exist.
- The dataset has not been run against a real model. That is blocked until one is approved.

### Rework round 1

An independent AI reviewer asked for three changes and suggested two more. All five were valid and are done.

| Finding | Before | Now |
| --- | --- | --- |
| Reviewers never received the rules to work alone, and were given a `check` command that needs the answers | Rules only in Roles | A "Reviewer instructions" section to send with the sheet holds the rules. The coordinator runs every command. The README says so too |
| 0 of 5 agreed printed `-0% to 43%` | Rounding made the lower bound slightly negative | Bounds are limited to 0 and 1. Tests cover 0 of 5 (`0% to 43%`) and 5 of 5 (`57% to 100%`) |
| Tests passed with the "not human" caution removed or an AI adjudicator ignored | Gap in the tests | Tests cover human, AI and synthetic contributors, and check that no caution appears when all are declared human |
| Sheet order was untested (optional) | Gap in the tests | A test checks that order follows the neutral id and not the dataset |
| `compare --write-adjudication` said nothing when there were no disputes (optional) | The next documented command failed on a missing file | It says no file was written and to run `resolve` without `--adjudication`. The protocol says the same, and a test runs that path |

- **Test first:** the interval and no-dispute tests failed before the fixes. My first interval test also demanded exact 0 and 1, which was too strict for floating-point results, so I changed it to check the bounds stay within 0 to 1.
- **Do the tests catch the defects?** In a temporary copy I put back six defects one at a time: each caution removed, the adjudicator's kind ignored, the `resolve` caution always shown, the sheet unsorted, and the limit removed. Tests failed for all six. The unchanged copy passed.
- `human` in these tests is a declared value in an invented file. Still no person has labelled anything.

## Alternatives and trade-offs

- **JSON vs a spreadsheet:** JSON matches the dataset and keeps the conversation beside its labels, but is less friendly to edit. `check` lists mistakes. A form or spreadsheet is worth adding if reviewers struggle.
- **Split per file vs per case:** a file-level split lets held-out cases live outside the repository. Mixing both in one file would expose them.
- **Leaving out `unsure`:** counting it as a normal label would treat two unsure reviewers as agreeing. Leaving it out can make agreement look higher, so the count is always shown.
- **A 30-case caution:** this is a rule of thumb I chose for the warning, not a standard or a target.
- **A statistics library:** not needed for two short formulas. Reconsider for more than two reviewers.

## Security, privacy and accessibility

- Everything is synthetic, and there are no network calls. The protocol asks for aliases rather than names.
- The protocol tells reviewers not to judge accent, grammar, fluency or background.
- It makes no fairness claim and lists where specialists are needed.

## Limitations and follow-ups

- The software cannot prove that a reviewer worked alone or that a held-out case is unseen. Both depend on people following the protocol.
- Anyone who has read the dataset, including the owner, is not fully blind on the current five cases.
- Two reviewers only. Evidence agreement is an exact match with no partial credit.
- The runner runs each case once. Repeated runs are manual until a later ticket needs them.
- V1-02 and V1-07 can use this format. Question wording and draft reports will need their own rubrics.

## Interview-ready explanation

"Before measuring a model, I built a way to check the answer key. Two people label the same synthetic cases without seeing the expected answers, and even the case ids are hidden because they gave hints. The tool reports raw agreement, a confidence interval and Cohen's kappa, says when kappa is undefined, and warns when the sample is too small. Disagreements go to an adjudicator, and only then are the labels compared with the dataset. No one has labelled the cases yet, so I can claim a tested process, not a validated benchmark."

## Review questions

1. Are the label definitions clear enough to tell `follow_up` from `clarify`?
2. Is leaving `unsure` out of the agreement figures, with its count shown, the right choice?
3. Is a file-level split enough for now?

**Owner actions:** name two reviewers and an adjudicator, label the five practice cases, arrange held-out cases stored outside this workspace, and agree thresholds only after a baseline.

## Approval

Accepted by reviewer agent on 2026-12-23, under the owner's delegation. This is AI review, not user or human approval.
