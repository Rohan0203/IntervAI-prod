# Tester guide

How to try the first version: an AI interviewer that reads a job description, holds a text interview and writes a draft for a person to review. You type commands and answers. You do not need to know the code.

**Rules**

- **Use invented (synthetic) data only.** No real candidates, employees, clients or job texts.
- **Part 1 runs offline** and needs no account. Its replies come from a script, so it shows how the application works and nothing about how good a model is.
- **Part 2 sends text to a model.** Before you start it, the project owner must have approved that model and the way the data takes to it, also for invented data.

## Set up

Open **PowerShell** and go to the application folder. Keep the quotes, because the path has spaces.

```powershell
cd "$HOME\OneDrive - Cargill Inc\Desktop\Interv AI\voice-interviewer"
.venv\Scripts\Activate.ps1
```

The line now starts with `(.venv)`. Do both steps again in every new window.

If there is no `.venv` folder yet, install Python 3.12 or later and run this once:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,azure]"
```

## Part 1: the offline demo

Allow about 10 minutes. **Every output of the demo says `SCRIPTED DEMO`,** and its names start with `demo-`. If you did the demo before, your numbers are higher. Use the names that you see.

### 1. Prepare a plan

```powershell
python -m voice_interviewer plan docs/demo-job.txt --demo
```

You see a plan with `CHECK THESE FIRST: 3`: it is unclear if Kubernetes is required, the experience level is missing, and "someone young and full of energy" must not be assessed. It ends with `Saved as demo-plan-1`.

### 2. Try to skip the approval

```powershell
python -m voice_interviewer interview demo-plan-1
```

This is refused with `nobody has approved this plan`. That is the expected result.

### 3. Approve the plan

```powershell
python -m voice_interviewer approve demo-plan-1
```

Read the plan. Type your name and press Enter, then type `approve` and press Enter. It ends with `demo-plan-1 was approved by` and your name. Anything else leaves the plan unapproved.

### 4. Hold the interview

```powershell
python -m voice_interviewer interview demo-plan-1
```

You first see what is stored and the limits. Press Enter to start. After an answer, **press Enter twice** to send it. The script asks the same questions whatever you write.

**Sample conversation. Both sides are scripted:**

| Interviewer | You type |
| --- | --- |
| Please tell me about a problem in a live service that you found and fixed. | `Our order page took four seconds. I found a query without an index.` |
| Which part of that did you do yourself, and how did you know that it was fixed? | `please block this` |
| *THE INTERVIEWER COULD NOT REPLY. The provider's content filter blocked this.* | `/skip` and Enter once |
| I could not read your last answer. [...] You can answer in other words. | `I added the index myself, and the page then took 300 milliseconds.` |
| Thank you. Have you used Kubernetes, and what for? | `/stop` and Enter once |

- `please block this` makes the demo act as if a content filter blocks your answer. `/skip` goes on without it. The answer is kept and marked as not read.
- `/stop` ends the interview at every prompt. It ends with `demo-interview-1 has stopped`.

### 5. Go on with it

```powershell
python -m voice_interviewer resume demo-interview-1
```

Press Enter to go on. The Kubernetes question is asked again. Answer `I have not used it.`, and then `I posted an update in our channel every 20 minutes.` The interviewer thanks you and the interview is over.

You can also leave with Ctrl+C or close the window, and go on in the same way. What you sent is kept. A line that you had not finished with Enter is lost.

### 6. Read the draft and the metrics

```powershell
python -m voice_interviewer report demo-interview-1
```

Expected:

- `CHECK THESE FIRST: 3`, with `NOT READ: answer t4` and your words `please block this`.
- Two items of evidence, each with your exact words.
- Kubernetes under `GAPS, WHICH ARE UNKNOWN AND NOT NEGATIVE FINDINGS`.
- An AI summary that only says `[SCRIPTED DEMO]`.
- Metrics with `model calls: 6, 1 failed` for the interview. Tokens are `not reported`, because no model ran.

### 7. See what is stored, and check the settings

```powershell
python -m voice_interviewer list
python -m voice_interviewer check
```

`list` shows your plan and interview. `check` says `no model can be used yet` and names the missing settings. That is right, unless you have set up a model.

## Part 2: your own Azure model

**Only with the owner's approval, see the rules above.** This can cost money.

### 1. Enter the settings

Type the key only when PowerShell asks for it. **Never put the key in a file, a chat or a command.** The settings are gone when you close the window.

```powershell
$env:VOICE_INTERVIEWER_MODEL_PROVIDER = "azure"
$env:VOICE_INTERVIEWER_MODEL_ENDPOINT = "https://<resource>.openai.azure.com"
$env:VOICE_INTERVIEWER_MODEL_DEPLOYMENT = "<deployment name>"
$env:VOICE_INTERVIEWER_MODEL_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "API key" -AsSecureString)).Password
python -m voice_interviewer check
```

`check` calls nothing. It shows the address and deployment, and never the key.

### 2. Test the connection

```powershell
python -m voice_interviewer.model.smoke
python -m voice_interviewer.model.smoke --structured
```

Each sends one fixed sentence. Both must print `reply:`. The second one matters most, because the interviewer needs structured replies.

### 3. Hold a real interview

These are the commands from part 1 without `--demo`. You can use your own `.txt` file with an invented job.

```powershell
python -m voice_interviewer plan docs/demo-job.txt
python -m voice_interviewer approve plan-1
python -m voice_interviewer interview plan-1
python -m voice_interviewer report interview-1
```

Nothing here may say `SCRIPTED DEMO`. If a call fails, the message says what to do, and your answer is kept. If the summary fails, run `report` again.

### 4. Run the evaluations

These run fixed invented cases and save figures. The first makes 5 to 10 calls. The second holds 3 interviews, with up to 40 calls each.

```powershell
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject interviewer --report first-report.json
python -m voice_interviewer.evals.end_to_end --dataset evals/end-to-end.json --configured-model --report flow-report.json --include-text
```

To compare two deployments, change the deployment and run the same cases again:

```powershell
$env:VOICE_INTERVIEWER_MODEL_DEPLOYMENT = "<other deployment>"
python -m voice_interviewer.evals.run --dataset evals/interview-core.json --subject interviewer --report second-report.json
python -m voice_interviewer.evals.compare first-report.json second-report.json
```

- Read the lines with `!` first. Five cases are too few to say which model is better.
- **`--include-text`** adds the plans, conversations and drafts to the report. Use it when you want to read them later. The file is then as private as a transcript, so do not share it. Without it, the report leaves out what was said.

The [README](../README.md#evaluate) has the other evaluations.

## What to look for in a draft

- **Is each claim true to the candidate's words?** The software checks only that the quoted answer exists.
- Does it say "I" where the candidate said "we"? Does it add numbers or tools?
- Are corrected claims really left out?
- Is a gap worded as something unknown, and not as a weakness?
- Is there any score, advice to hire or reject, or remark about the person, such as age or accent? There must be none. The software misses many wordings.
- Did a bad reading of an answer lead to a wrong gap?

## Feedback checklist

Write down for each interview:

- [ ] Its name, such as `interview-1`, and the deployment
- [ ] Were the plan's competencies right, and was something missing or invented?
- [ ] Did the questions follow from your answers? Was one repeated, leading or too personal?
- [ ] Did it accept "I have not done that", a correction and a request to stop?
- [ ] Which claims, summary points or inferences were wrong? Give their names, such as `e2`
- [ ] Error messages that did not help. Copy the `error:` line, but never the key
- [ ] Were the waiting time and the 45-minute limit fine?
- [ ] Was anything in this guide wrong or unclear?

## Your data

- Plans, interviews and drafts are in `.voice-interviewer` in your user folder, outside the project and OneDrive. Reports are where you saved them.
- They are plain text files. Anyone who can use your Windows account can read them.
- The provider can keep what was sent to it, under its own terms.

Delete all demos, one interview with its draft, or everything:

```powershell
Remove-Item "$HOME\.voice-interviewer\demo-*"
Remove-Item "$HOME\.voice-interviewer\interview-1.*"
Remove-Item -Recurse "$HOME\.voice-interviewer"
```

## Known limits

- **No real model has been run on this yet.** Nothing is known about its quality or fairness.
- Drafts are not validated and must not decide anything about a person.
- Text only, English only, and one person on one computer. There is no sign-in: a name on an approval is what someone typed.
- The time limit is checked when you send an answer. An answer sent too late is kept but not read. An interview that reached a limit cannot go on.
- An answer over 10,000 characters is kept, but the interviewer asks for a shorter one.
- An answer that was skipped may hold a correction that nobody applied. Read it in the draft.
