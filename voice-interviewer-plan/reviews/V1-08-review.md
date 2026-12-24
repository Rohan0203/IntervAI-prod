# Ticket review: V1-08 - Metrics and observability

- **Status:** accepted by reviewer agent, 2026-12-24.
- **Prerequisites and scope:**
  - V1-03 and V1-06 are accepted.
  - Included: metrics for every evaluation run, a comparison of saved reports, an optional local viewer (MLflow), and the small follow-ups from earlier reviews.
  - Excluded: a real-model run (V1-07), holding an interview (V1-09), and dashboards or alerts for production (V4-03).
- **Not done:** no model or provider was called. **Metrics of a real model are blocked** until the owner runs one. All figures below come from scripted replies or a local stub.

## Problem

The owner wants to run the tests with their own Azure model, see how the application performs, and compare two deployments or two prompt versions. The reports so far had only pass, fail and error counts. They left out waiting time, tokens and the exact code, and gave no warning that five cases prove little.

## Concepts

- **Accuracy and reliability are different questions.** Accuracy: of the cases that could be judged, how many passed? Reliability: how many calls failed, and how often did we have to retry? A timeout says nothing about the quality of an answer, so it counts as neither right nor wrong.
- **Percentiles:** p50 is the middle waiting time and p95 is the value that 95% of the calls do not exceed. An average would hide a few very slow calls. With fewer than 20 calls p95 is simply the slowest call, and the output says so.
- **Interval:** 3 of 4 passed is 75%, but the true rate may be anywhere from 30% to 95%. The code uses the Wilson interval, which also works for few cases and when all pass.
- **Telemetry privacy:** a metric should show how something went, not what was said. A tool that shows metrics can also send its own usage data, which has to be switched off.

## Approach

| Part | What it does |
| --- | --- |
| `summarize_calls(calls)` | Calls, failures, retries, latency, tokens and error types. Takes the calls of an evaluation or of an interview (`record.calls`), so V1-09 can use it |
| `measure(...)` | Adds accuracy with its denominator and interval, and results by behavior and stage |
| `evals.compare a.json b.json` | Compares two or more saved reports. Needs no extra package |
| `evals.viewer add` and `serve` | Copies figures to a local MLflow store and shows it in a browser |

**What each run records now:** besides the results, the sample size, metrics, details of each call, prompt versions, model settings, the git commit with a flag for uncommitted changes, a run id, and a hash of the dataset's cases. The dataset version, application version and times were already there.

**Failure and uncertainty**

| Situation | What is shown |
| --- | --- |
| The provider reports no tokens | "not reported" and the number of such calls. Never zero |
| A case ends in an error | Not part of the accuracy. The number is shown next to it |
| Fewer than 30 judged cases | A small-sample warning and the interval |
| A scripted fake or an endpoint on this machine | A label, "checks passed, not an accuracy", and no percentage |
| A subject given as `module:function` | Calls "not recorded", because the application cannot see them |
| The commit is not known | "not known", for example without git or for an installed copy |

**Comparison**

- Different datasets, dataset versions, splits or cases are **refused**, also if a case was edited under the same version.
- A fake or local run next to a real one gets a clear warning, and no row is called accuracy.
- It warns if more than one thing differs, such as model and prompt, because then the cause is not clear.
- It names each pair of runs whose intervals overlap, and lists the cases that came out differently. It never says which run is better.

**No cost figure:** prices are not known. The tokens let the owner work it out.

## Code walkthrough (reading order)

1. [metrics.py](../../voice-interviewer/src/voice_interviewer/metrics.py): `summarize_calls`, `percentile` and `describe_calls`.
2. [report.py](../../voice-interviewer/src/voice_interviewer/evals/report.py): `measure`, `wilson_interval`, `run_metadata`, `code_version` and `load_report`. `load_report` names each field it reads, so reasons and interview text cannot get any further.
3. [run.py](../../voice-interviewer/src/voice_interviewer/evals/run.py): `CallLog`, which keeps the details of each call. [end_to_end.py](../../voice-interviewer/src/voice_interviewer/evals/end_to_end.py) takes them from the session record.
4. [compare.py](../../voice-interviewer/src/voice_interviewer/evals/compare.py): `_require_same_cases` and `_warnings`.
5. [viewer.py](../../voice-interviewer/src/voice_interviewer/evals/viewer.py): `figures`, `server_command` and `server_environment`.
6. Tests: [test_metrics.py](../../voice-interviewer/tests/test_metrics.py), [test_compare.py](../../voice-interviewer/tests/test_compare.py), [test_metrics_privacy.py](../../voice-interviewer/tests/test_metrics_privacy.py), [test_viewer.py](../../voice-interviewer/tests/test_viewer.py).

## MLflow trial

I installed `mlflow==3.19.0` in a temporary environment with a space in its path before I touched the shared one.

| Check | Result |
| --- | --- |
| Conflicts | None. `pip check` is clean, and the pinned pydantic and openai did not change |
| Size | 94 packages, 717 MB and about 28,700 files in the trial, with pydantic and openai. In the shared `.venv` 79 packages were new and none changed |
| Windows path length | Long paths are off on this machine. The longest path inside the packages has 119 characters, and 219 with the real folder. The limit is 259 |
| Spaces in the path | SQLite store, artifact address and server work |
| Usage telemetry | Off, checked by behavior, see below |
| Files | Only `mlflow.db` and a `.gitignore` in the store. Nothing in the home folder |
| Server | Listens on 127.0.0.1 only |

**How telemetry was checked:** a hook in Python wrote down and stopped every attempt to reach another machine, also in the processes that MLflow starts.

- Without our settings, adding a report and starting the server tried `config.mlflow-telemetry.io`, and opening the UI's telemetry address tried a `cloudfront.net` host. So the hook works, and nothing left the machine.
- With our settings there was no attempt at all.
- MLflow turns telemetry off by itself under pytest. The tests remove that, or they would prove nothing.

**Not checked: what the page requests in a browser.** Edge did not load the page without a window on this machine. In those attempts Edge itself contacted Microsoft's services, as it does at every start. The server tells the page that telemetry is off, and the page sends its usage data only to the local server. The page's code contains `cdn.plot.ly` as the source for map charts, which our figures do not use.

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12.0.

| Command | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q` with the 30 test files split into four groups that ran at the same time | After the rework: 172 + 269 + 530 + 365 = 1336 passed, none skipped (1249 before this ticket). In the first round I got 1313 passed, but the reviewer got **1312 passed and 1 failed**. My clean run was luck, see below |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.end_to_end --dataset evals/end-to-end.json --fake-replies evals/end-to-end-fake-replies.json --report <file>` | 3 pass, 19 calls, tokens not reported, exit 0. **Scripted fake** |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.compare <first> <second>` with two such reports | Compared, both labelled as scripted, exit 0 |
| The same with reports of two different datasets | Refused with the reason, exit 2 |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject interviewer` without settings | 5 errors that name the missing settings, no accuracy, exit 2 |
| `.venv/Scripts/python.exe -m voice_interviewer.evals.viewer add` and `serve`, then Ctrl+C in its own window | Runs added and served. The server stopped and its port closed, exit 0 |
| Any dataset with a real model | **Blocked**, not run |

**Figures worked out by hand:** a scripted run of five cases has six calls: pass after a refused reply, pass, fail, timeout, pass.

| Figure | By hand | Reported |
| --- | --- | --- |
| Accuracy | 3 / (3 + 1) = 75%, one error left out | the same |
| Attempts and retries | 1 + 3 + 1 + 1 + 2 + 1 = 9, so 3 retries | the same |
| Latency of usable calls: 0.5, 2, 3 and 4 s | p50 2 s, p95 4 s | the same |
| Latency of failed calls: 1 and 10 s | p50 1 s, p95 10 s | the same |
| Input tokens | 10 + 20 + 30 + 0 = 60, two calls without a count | the same |

A second test does this for each stage of an end-to-end run. The interval matches Newcombe's published example (81 of 263: 25.5% to 36.6%).

**Content leak:** tests put marker words into the job text, answers, model replies, notes and error messages, and the key and address into the stub's answers. They look for them in the metrics, the comparison and the raw bytes of every file in the MLflow store. None were found. The marked reports were made with the interview text included.

**Do the tests catch defects?** I put 24 defects into temporary copies, one at a time, such as counting errors as wrong, adding missing tokens as zero, or recording the endpoint. All 24 were caught, and the unchanged copy passed. I wrote most tests after the code, so this check matters more than usual.

### Rework round 1

The reviewer required four fixes. I wrote tests first and saw them fail, except the one for another MLflow version, which I first ran after the fix.

| Finding | Fix |
| --- | --- |
| **Runs were lost.** The viewer recognized a run by its figures and times, so two runs with equal figures in the same second became one. This also made a test fail at random | Each run gets a random id when it starts. The same report is still added only once. A report without an id is refused |
| **Changed cases were compared.** Only case ids were checked, so an edited answer or expected action got through, and a renamed behavior crashed | The report has a hash of the cases, and a mismatch is refused with exit code 2. The order and layout of the file do not matter. Behaviors are compared too |
| **"Any difference is chance" was wrong.** A provider can change a model without notice, and settings can be unknown | It now says that no *recorded* part differs and what can still cause a difference. If something is not known, such as the dataset content or exact code, it names that |
| **The overlap warning got lost with three runs.** It needed all intervals to overlap | Each overlapping pair is named |
| **A damaged store gave a traceback and exit code 1** | A clear message and exit code 2 for `add` and `serve`. This covers a file that is no database, a cut-off one, one of another program and one of another MLflow version. The file stays unchanged |

- **Two defects that the tests had missed** now have tests: retries of a call that was never sent, and one scripted call among real ones. The code was right in both cases.
- **"It is a good fit for this role"** had lost both its refusal and its mark. It is marked again for the reviewer, and never refused.
- **Is the random failure gone?** The test passed 21 of 21 times in a loop. A new test also forces the cause: equal figures and equal times.
- **Do the new tests catch defects?** I put 12 defects into a temporary copy, one at a time. All were caught.
- `serve` now gives exit code 2 for every failure of the server, such as a port in use. I did not test that case.

### Follow-ups from earlier reviews

| Item | Result |
| --- | --- |
| The fake can report tokens | `FakeCall(reply, usage, latency_seconds, attempts)`. Missing by default |
| Sample size and git commit in reports | Done |
| The socket closes after an Azure timeout | Asserted. It did already |
| Test network guard | Also covers `connect_ex` and `sock_connect` |
| "It is suitable for the job" cost the summary | It no longer does. It is still marked for the reviewer, and so is "It is a good fit for this role" |
| Slow pattern in the draft check | It took 4 s for 20,000 spaces here. Now under 0.05 s, with a test |
| V1-06 review | "unless `--include-text` was used" added. Its acceptance text is unchanged |

## Alternatives and trade-offs

- **Built-in comparison and MLflow:** the comparison is enough for a few runs and always works. MLflow adds charts and a history, but is very large for this. It is optional for that reason.
- **Refuse other dataset versions instead of warning.** A comparison of different cases looks convincing and means nothing. The cost is that an old baseline must be run again.
- **Failed calls have their own latency.** One figure for all would hide timeouts, or let quick failures make the model look fast.
- **MLflow gets no accuracy for fake runs,** only `checks_passed_NOT_ACCURACY`, in a separate experiment. It would otherwise chart them next to real ones.
- **The report is saved only with `--report`,** as before. The decisions file said "always" and is corrected.
- **A report without a run id is refused by the viewer.** Only reports made before this rework have none. Recognizing them by their content is what lost runs before. The comparison still reads them, with a warning that their cases may differ.

## Security, privacy and accessibility

- Metrics hold names, numbers and error types. The endpoint address and key are never recorded.
- **The `reasons` in a report are not metrics.** They can quote a wrong value or the message of an unexpected error. The comparison and the viewer do not read them.
- Reports made with `--include-text` stay separate. The viewer copies only their figures.
- The MLflow server gets a short list of environment variables, so the model key does not reach it.
- The server has no sign-in. Any program on this machine can read the figures while it runs.
- MLflow has an assistant and other features that can call a model. The README says not to turn them on.
- The comparison is plain text, and warnings are words and not colors. MLflow's own accessibility was not checked.

## Limitations and follow-ups

- **The interval covers chance only.** The cases were written by an AI and are not a sample of real interviews. The same model can also answer differently next time, so repeat a run before relying on a small difference.
- Accuracy means that the automatic checks passed. A person still has to read the output.
- Failed calls often report no tokens but may still be billed.
- The first start of the viewer can take a minute or more, and the tests that start MLflow take from two and a half to more than six minutes, depending on how busy the machine is.
- **The shared `.venv` is in a OneDrive folder,** so OneDrive may upload the 700 MB. The owner can remove it with `pip uninstall`, or move the project out of OneDrive.
- MLflow brings many packages that need security updates. V4-03 should decide on the tool for production separately.

## Interview-ready explanation

"I added metrics to an AI interviewer's evaluation. Each run records accuracy with its denominator and a confidence interval, waiting times, retries, tokens and the exact code version. Errors are kept apart from wrong answers, and missing token counts are never treated as zero. Two runs can be compared only if they used the same cases, and scripted runs are never shown as model performance. A local MLflow viewer is optional. I checked that its usage reporting is off by watching the network calls, with a control run in which it was on. So far this ran on scripted replies, so it shows that the measuring works, not how good a model is."

## Review questions

1. Is refusing to compare different dataset versions right, or should it only warn?
2. For the owner: is MLflow worth its size in the shared environment, or is the built-in comparison enough?
3. For the owner: is 30 judged cases a sensible limit for the small-sample warning?

## Approval

Accepted by reviewer agent on 2026-12-24, under the owner's delegation. This is AI review, not user or human approval.
