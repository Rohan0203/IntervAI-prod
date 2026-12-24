# Ticket review: V1-02 - Job-context-to-plan workflow

- **Status:** accepted by reviewer agent, 2026-12-23.
- **Prerequisites and scope:**
  - V0-04, V1-01 and V1-03 are accepted.
  - Included: one function that turns a job text into an unapproved plan, a readable review text, a development dataset for plan preparation, and two fixes carried over from V1-03.
  - Excluded: a command line for preparing and approving plans (V1-09), interviewing (V1-04) and stored metrics (V1-08).
- **Not done:** no real model has been called. The real-model evaluation is **blocked on the owner's Azure configuration**, so nothing is known yet about the quality of the plans.

## Problem

A job text is often unclear, contradictory or incomplete. The interviewer needs a plan that says what to assess and why, and a person must be able to check it quickly. A model can write the plan, but it can also invent requirements, hide doubts, or follow instructions someone put in the job text.

## Concepts

- **Source grounding:** every requirement carries exact quotes from the job text. Code can check that a quote exists. Only a person can judge whether it supports the requirement.
- **Human in the loop:** the model suggests, a person approves. An unapproved plan is a different type, so it cannot be used by mistake.
- **Prompt injection:** text that is meant as data contains instructions, and the model may follow them.
- **Checks that do not depend on wording:** two good plans use different words, so the evaluation looks at which passages a plan quotes.

## Approach

`prepare_plan(job_text, mode, model)` makes one model call and returns a `PlanProposal`: the unapproved plan, the prompt version and the call details.

- **The model suggests** the role, competencies, other requirements and concerns.
- **The code sets** the ids, version, mode and source text. The model's reply has no field for these or for approval, and an extra field is rejected.
- **Invalid output is rejected whole.** Examples are an inexact quote, a repeated name, or a conflict with only one quote. The error is `InvalidOutputError` and names the item. Nothing is dropped, repaired or retried.
- **A competency cannot be "absent".** The model can only suggest competencies that quote the text. Missing details go under other requirements.
- **Concerns** are passages that must not be assessed: personal characteristics, demands unrelated to the job, and instructions hidden in the text.

`render_plan(plan)` gives the reviewer plain text. Everything ambiguous, conflicting, absent or concerning comes first, with quotes. Source lines that no item quotes come last, so an ignored requirement can be noticed. If a concern overlaps a quote used for a requirement, the text shows a warning. Approval is the existing, separate `approve` step.

## Code walkthrough (reading order)

1. [planning.py](../../voice-interviewer/src/voice_interviewer/planning.py): the prompt, the draft types, `prepare_plan`, then `render_plan`.
2. [plan.py](../../voice-interviewer/src/voice_interviewer/plan.py): the new `Concern` and `InterviewPlan.concerns`.
3. [plan-preparation.json](../../voice-interviewer/evals/plan-preparation.json) and [plan_check.py](../../voice-interviewer/src/voice_interviewer/evals/plan_check.py): the cases and how they are checked.
4. [dataset.py](../../voice-interviewer/src/voice_interviewer/evals/dataset.py) and [run.py](../../voice-interviewer/src/voice_interviewer/evals/run.py): the new `task` field and the `prepare-plan` subject.
5. [schema.py](../../voice-interviewer/src/voice_interviewer/model/schema.py) and [fake.py](../../voice-interviewer/src/voice_interviewer/model/fake.py): the carried-over fixes.
6. [test_planning.py](../../voice-interviewer/tests/test_planning.py), [test_plan_answers.py](../../voice-interviewer/tests/test_plan_answers.py) and [test_plan_check.py](../../voice-interviewer/tests/test_plan_check.py).

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12, pytest 9.2.0, pydantic 2.14.4 and openai 3.76.1.

| Command | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q` | 610 passed |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.run --dataset evals/plan-preparation.json --subject always-follow-up` | 12 fail, exit 1, as expected: this baseline does not make plans |
| The same with `--subject prepare-plan` and no model configured | 12 error, exit 2, naming the missing settings |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject always-follow-up` | 1 pass, 4 fail, so the first dataset still runs |

- **Real-model evaluation: blocked.** The `prepare-plan` subject was run successfully only against a local stub with a scripted reply. That proves the wiring and is not a result.
- **Dataset:** `plan-preparation` version 3 has 12 development cases, two for each of six behaviors, across all three modes. **An AI wrote the expectations, and no person has reviewed them.** The ticket asks for evaluation against reviewed examples, so that part is still open.
- **Can the checks pass and fail?** I wrote good plans by hand for all 12 cases, including short quotes, quotes in parts and skills split in two. All pass. Bad plans fail for the right reason, including clear requirements marked unclear, one side of a conflict, a few letters, and unrelated quotes. These plans test the checks, not a model.
- **Do the tests catch defects?** In the latest round I put 25 defects into temporary copies, one at a time. 24 were caught. The other removed a white-space check that turned out to have no effect, so I deleted that check. The unchanged copy passed.
- **Unstable test found and fixed:** one full run failed because a random plan id happened to start with the prompt version `plan-1`. The version is now `plan-prompt-1`, which cannot match an id.
- **Unstable V1-03 timing tests fixed:** see rework round 2.
- **Carried-over fixes:** a described self-reference inside a list, or through another type, now raises the documented `TypeError`. The fake rejects every output type that the Azure adapter rejects, checked by the shared contract tests.

### Rework round 1

The reviewer required five fixes. I wrote the examples as tests first; 44 tests failed before the fixes.

1. **Good answers were rejected.** Expected passages were too long, and each single quote had to cover half of one. They are now a few key words, and an item's quotes count together if they include more than half of those words. Skills that a plan may split are separate passages.
2. **Over-flagging passed.** Every case now lists what the text states clearly. Marking that unclear or raising it as a concern fails, and so does calling a detail absent when the text gives it. Round 2 corrected some of these lists.
3. **Some invisible characters were shown raw.** The review text now escapes everything Unicode says should be ignored when displayed, and characters named as blank or filler. Accented and non-Latin text stays readable.
4. **A partial overlap gave no warning.** The warning now compares positions in the source.
5. **The absent-name check had no test.** It has three now.

The job texts of `ambiguous-01` and `conflicting-02` were also simplified, so that each point has one clear key phrase. The dataset version went from 1 to 2.

### Rework round 2

The new over-flagging lists rejected some careful plans, and one V1-03 test was unstable. Nine new good plans and a speed test failed before the fixes.

1. **Tools:** sentences such as "We use Jenkins" do not say whether experience is required, so a plan may now flag them as unclear. This applied to four cases.
2. **Level and years:** a level says nothing about years, and years say nothing about a level. A plan can now call one absent when the text gives only the other. I checked all 12 cases. Only `clear-01`, `conflicting-01` and `absent-details-02` give both.
3. **Two smaller corrections of the same kind:** the title in `clear-02` and the working days in `clear-01` are no longer listed as clear, because they leave the level and the hours open. The dataset is now version 3. The job texts did not change.
4. **Timing tests:** the timeout itself was correct, but the tests allowed too little time on a busy machine. I used the reviewer's design for the retry case and widened the other timeout tests. With every core busy, 8 of 8 rounds of the four Azure timing tests passed. A planted per-attempt timeout is still caught. The full suite took 24 seconds.
5. **Slow review text:** quoting one frequent letter made `render_plan` take seconds on a 10,000-character text. It now marks positions once instead of comparing every pair, and a test limits it to 2 seconds.

## Alternatives and trade-offs

- **No correction attempt:** a wrong character in a quote rejects the plan, and the caller has to run it again. This keeps failures visible and lets V1-07 measure how often they happen. If they are common, one reported correction attempt is the next step.
- **New `concerns` field in the accepted V1-01 plan model:** ordinary requirements with a note would have needed no change, but the interviewer could then have treated a personal characteristic as a fact about the role. Plan files saved without the field are no longer valid; none exist.
- **The job text is the whole user message:** there is no closing marker that a job text could imitate.
- **Unusable model output counts as `fail`, not `error`:** the model did answer, so it says something about quality. Timeouts, refusals and cut-off replies stay `error`.
- **`task` is optional in a dataset file:** without it the file is read as the original format, so `interview-core.json` did not need a new version.
- **No new dependencies.**

## Security, privacy and accessibility

- **Prompt wording cannot stop injection.** A real model may still follow instructions in a job text. The real controls are that the reply cannot set approval, mode or source, that every quote is checked, and that a person approves the plan. A misleading item with a genuine quote passes the code checks, so the reviewer has to catch it.
- The review text escapes line breaks and characters that leave no mark, so a job text cannot imitate a heading or hide words. Some emoji and scripts that use joining characters show codes as a result. Look-alike letters from other alphabets are not detected.
- Errors name the item and problem, not the quote or job text.
- The job text goes to the configured provider. Use synthetic text only until the owner approves more.
- The review output is plain text with no color or symbols needed to understand it. It has not been tested with a screen reader.

## Limitations and follow-ups

- The code cannot tell whether a quote supports a requirement, whether a name or note is right, or whether the model missed a doubt. The role is not checked against the text; the review text only says when its words are not there.
- The list of unquoted lines works by line. In a job text written as one long paragraph, it hides omissions. An item that quotes the whole text empties the list.
- **The evaluation misses some bad names.** A personal characteristic or obeyed instruction passes if its name avoids the listed terms and its quotes are unrelated, such as "Native-level English", "Youthful energy" or "Commitment to Tamsin". A longer word list would not solve this, so a person has to read the names.
- The key words and terms can still misjudge an unusual but good plan, for example one that names a missing detail in other words. Check failures by hand before counting them against a model.
- Some expectations are judgment calls, such as which passages count as clear. For example, `clear-02` accepts a plan that calls "team of five" ambiguous. A person should confirm them before the results are used.
- Twelve cases are too few for a general accuracy claim.
- Reports do not yet record the prompt version or model. V1-08 needs to add them, and must show when a result came from a local stub.
- V1-04 must not pass `concerns` to the interviewer.

## Owner actions

1. Configure the model, then run the plan evaluation shown in the [README](../../voice-interviewer/README.md).
2. Have a person review the expectations in `plan-preparation.json`. One question for them: should `clear-02` accept "team of five" marked as ambiguous?

## Interview-ready explanation

"I built a step that turns a job description into an interview plan. The model suggests the content, but every requirement needs an exact quote, which code checks, and one bad quote rejects the plan. Doubts, contradictions and missing details are shown to the reviewer first, and only a person can approve. For evaluation I check which key passages a plan quotes, so most differences in wording do not matter, but a person still has to read the names and notes. So far this is tested with a scripted fake, which proves the wiring and not the quality of the plans."

## Review questions

1. Is rejecting the whole plan for one inexact quote right, or should there be one reported correction attempt?
2. Is the separate `concerns` field worth the change to the V1-01 plan model?
3. Are the dataset expectations fair to a good model that words or sorts things differently?

## Approval

Accepted by reviewer agent on 2026-12-23, under the owner's delegation. This is AI review, not user or human approval.
