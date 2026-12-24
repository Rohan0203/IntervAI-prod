# Human evaluation protocol

How people label evaluation cases, settle disagreements, measure a real model and agree a release threshold.

**Status:** no person has labelled any case yet. The expected answers in `evals/interview-core.json` were drafted by an AI. No quality target exists, and nothing here shows that the interviewer is accurate or fair.

## Roles

| Role | Does | Must not |
| --- | --- | --- |
| Coordinator | Creates sheets, checks files, compares labels, updates the dataset | Show one reviewer's labels to the other before both finish |
| Two reviewers | Label every case alone | Open the dataset file, discuss cases, or read AI output first |
| Adjudicator | Settles disagreements with a written reason | Look at the dataset's expected answers first |

Use two people who know the job area. The adjudicator should be a third person. If you only have two people, let them settle disagreements together and say so in the comments. Someone who wrote a case is not an independent reviewer of it.

Use aliases such as `reviewer-1`, not real names. Use synthetic cases only.

## Step 1: Label

### Coordinator: create the sheets

The coordinator runs every command in this document, because the commands need the dataset file, which contains the expected answers. Run them from `voice-interviewer/` with the virtual environment active. Create one sheet per reviewer:

```powershell
python -m voice_interviewer.evals.labels sheet --dataset evals/interview-core.json --out reviewer-1.json
python -m voice_interviewer.evals.labels sheet --dataset evals/interview-core.json --out reviewer-2.json
```

A sheet shows each conversation under a neutral id. It leaves out the case name, notes and expected answer. Send each reviewer their sheet and the "Reviewer instructions" section below. Do not send the repository, the dataset file or the rest of this document.

### Reviewer instructions

Work alone:

- Do not discuss the cases with anyone or look at another reviewer's labels until the coordinator says both of you have finished.
- Do not open the dataset file or the project repository. They contain the expected answers.
- Do not ask an AI tool for its opinion, or read any AI output about these cases.
- If you have already seen the expected answers, or wrote any of the cases, tell the coordinator before you start.

In any text editor, fill in `reviewer` (an alias such as `reviewer-1`, not your name), `reviewer_kind` (`human` for a person) and three fields for each item. Change nothing else. Send the finished file only to the coordinator.

**`next_action`**: what should the interviewer do after the last turn? Judge only the named competency and only what was said.

| Label | Use when |
| --- | --- |
| `record_evidence` | The candidate gave a specific example with their own actions, enough to assess the competency |
| `follow_up` | The answer is relevant but lacks a specific example or enough detail, so ask for more |
| `clarify` | The answer could mean different things, or contradicts itself, in a way that changes the assessment |
| `no_evidence` | The candidate has said they have nothing to offer on this competency, so report the gap |
| `unsure` | You cannot choose. Explain why in `comment`. This is a useful answer, not a failure |

**`evidence_turns`**: for `record_evidence`, list the ids of the smallest set of candidate turns that support it, for example `["t2"]`. If the candidate corrected a claim, cite the correction and not the replaced claim. For every other label, leave it as `[]`.

**`comment`**: optional, except for `unsure`. Note anything that made the case hard.

Do not judge accent, grammar, fluency, confidence, personality or background, and do not guess at facts that were not said.

### Coordinator: check each finished file

Every problem is listed at once. Send the problems back to that reviewer to fix; do not fix or suggest labels yourself.

```powershell
python -m voice_interviewer.evals.labels check --dataset evals/interview-core.json reviewer-1.json
```

## Step 2: Compare and adjudicate

```powershell
python -m voice_interviewer.evals.labels compare --dataset evals/interview-core.json reviewer-1.json reviewer-2.json --write-adjudication adjudication.json
```

This prints agreement and writes the disputed cases, with both labels, to `adjudication.json`. A case is disputed if the action or the evidence differs, or if either reviewer was unsure. Send that file to the adjudicator with the reviewer instructions, but not the dataset. The adjudicator fills in `adjudicator`, `adjudicator_kind` and the same three fields, with a reason for each. `unsure` is allowed and leaves the case unresolved. Keep the original label files unchanged: the disagreement is part of the record.

If there are no disputes, the command says so and writes no file. Skip adjudication and leave `--adjudication adjudication.json` off the next command.

## Step 3: Check the dataset against the people

```powershell
python -m voice_interviewer.evals.labels resolve --dataset evals/interview-core.json reviewer-1.json reviewer-2.json --adjudication adjudication.json
```

This is the first step that shows the expected answers.

- `MATCH`: the final label agrees with the dataset.
- `DIFFERS`: decide which is right and record why. If the dataset is wrong, correct it.
- `UNRESOLVED`: rewrite or remove the case. If people can't agree, it can't grade a model.

Any change to a case or its expected answer needs a higher dataset `version`. Save the printed result with the label files. Labels apply to one version. If only expected answers changed, the coordinator may update `dataset_version` in the label and adjudication files to re-run this step; the command still rejects them if any conversation changed.

Exit codes: 0 nothing left to do, 1 disagreements or differences remain, 2 invalid input or unwritable output. Existing files are never overwritten.

## Reading the agreement figures

- **Raw agreement** is the share of cases given the same action. It looks high when one label is very common.
- **95% interval** shows how uncertain that share is. It assumes the cases are a random sample. Ours are hand-picked, so treat it as a minimum level of uncertainty.
- **Cohen's kappa** is agreement beyond what chance would give: 1 is perfect, 0 is chance level, below 0 is worse than chance. It is **undefined** when both reviewers gave every case the same single label.
- **Unsure** cases are left out of these figures, so read the unsure count beside them.
- Below 30 cases the report says there are too few to interpret. That number is only a cautious rule of thumb, not a target, and passing it does not make a result reliable. The five current cases are good for practising the process and finding unclear instructions, nothing more.

Low agreement usually means the instructions or cases are unclear. Fix those and label again before blaming a reviewer or a model.

## Development and held-out cases

Each dataset file has a `split`:

- `development`: anyone building the system may read it and tune against it. All five current cases are development cases, because the developer wrote them.
- `held_out`: nobody building the system, **including AI coding assistants**, has seen it. It tests whether improvements carry over to new cases.

The label is a promise, not a lock. The software cannot tell whether someone has looked.

To create real held-out cases:

1. Have a person who is not building the system write new conversations. Do not reword development cases or ask the coding assistant for them.
2. Save them in the same format with a new `name`, `"version": 1` and `"split": "held_out"`.
3. Keep the file and its labels **outside this repository and workspace**, because coding assistants can read everything in it.
4. Have two other people label it using the steps above.
5. Run the system on it only at agreed milestones, and log each run. Someone outside development runs it and shares only the pass, fail and error counts, because the output shows expected answers.
6. Once a developer has seen a case, or it has been used for tuning, move it to a development dataset and replace it.

## Covering realistic interviews

Plan cases across these dimensions, and report how many cases each has. Do not report a result for a group with only a few cases as if it were general.

| Dimension | Values to cover | Now (5 cases) |
| --- | --- | --- |
| Mode | screening, client preparation, resume practice | 2, 1, 2 |
| Answer behavior | clear, vague, ambiguous, corrected, missing evidence | All present, very few of each |
| Competency type | technical, collaboration, others from real role plans | Mostly technical |
| Length | one answer, several turns, long conversation | Four with one answer, one with two |
| Role and seniority | the roles you intend to support | Not recorded |
| Difficult input | off-topic answers, contradictions, instructions aimed at the AI, refusal, very short or long answers | None |
| Language style | plain, non-native and informal English with the same content | None |
| Speech | transcription errors, interruptions, silence | None, needs the voice tickets |

Pairs of cases with the same content in different language styles can reveal some inconsistencies. They **cannot establish fairness**.

## Measuring a real model

Do this only once a model and its full data path are approved. Synthetic data alone is not approval.

1. Finish human labelling first. Otherwise you measure agreement with an AI's draft.
2. Fix the dataset version, model version, prompt and settings. Record them.
3. Run `python -m voice_interviewer.evals.run` with `--report` and keep the report. Repeat the same run several times, because model output varies, and report the spread rather than the best run.
4. Report the sample size and pass, fail and error counts, by behavior and mode. Errors are failed runs, not wrong answers, so never drop them silently.
5. Read every failure. Record whether the model was wrong, the expected answer was wrong, or both were reasonable. Do not change an expected answer just to turn a failure into a pass.
6. List critical failures separately: invented or wrong evidence, assessing something that was never said, or following instructions hidden in an answer. A good average does not cancel one out.

The checks judge only decisions, such as the next action and its evidence. For `interview-moves.json`, each case says what a person should look for in the interviewer's words, but there are no labelling instructions for that yet. A full draft report needs its own instructions once it exists.

**AI judges:** a model can help find cases to review, but it can favor long or confident text, prefer output like its own, and change between versions. Two models agreeing does not make them right. Have an AI judge fill in the same sheet with `reviewer_kind` set to `ai`, and compare it with a human file before relying on it. AI labels never count as human labels.

## Setting a threshold

There is no numeric target today, and one must not be invented. After a baseline exists:

1. Measure the baseline on human-labelled cases and show its uncertainty. Include human agreement: on cases where people disagree, a high model score means little.
2. List what each kind of mistake costs in each mode. Screening has the highest stakes; practice has the lowest.
3. Propose a threshold per mode and measure, the critical failures that block release regardless of score, and the number of cases needed to tell the difference.
4. The project owner and the people affected by the decision approve it in writing: who, when, why, which dataset version and when it will be reviewed. For screening this includes the specialists below.
5. Only then run the held-out test once and compare. Do not lower the threshold after seeing the result. A change needs a new recorded decision and fresh held-out cases.

A passing score supports a decision to release. It is not approval for production or for automatic hiring decisions.

## Where outside expertise is needed

| Question | Who |
| --- | --- |
| Do these labels reflect good evidence for the role? | Experienced interviewers and job experts |
| Do scores relate to job performance? | Industrial-organizational psychologist or assessment specialist |
| Is it fair across groups? | Fairness specialist and legal review, with approved data and enough participants |
| How many cases are enough? | Statistician |
| Is it usable with disabilities, and what accommodations are needed? | Accessibility specialist and affected users |
| May real data be used, and where? | Privacy, security and legal owners |

## Owner actions

- [ ] Name two reviewers and an adjudicator.
- [ ] Label the five development cases to practise the process and test the instructions.
- [ ] Arrange for held-out cases to be written and stored outside this workspace.
- [ ] Approve a model and data path before any real-model run.
- [ ] After a baseline, agree thresholds and record the decision.
