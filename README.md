# Interv AI

This folder contains the planning and personal Claude Code setup for a new voice interviewer. The application is in `voice-interviewer/`.

Start with [project state](PROJECT-STATE.md), then the [workplan](voice-interviewer-plan/README.md) and [ticket backlog](voice-interviewer-plan/TICKETS.md). [Context engineering research](voice-interviewer-plan/CONTEXT-ENGINEERING-RESEARCH.md) compares knowledge graphs with simpler options.

## Using Claude Code

Open a terminal in this folder and start Claude Code, subject to your account and data-processing approvals:

```powershell
Set-Location (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Interv AI')
claude
```

In the session, check `/context all` for `CLAUDE.local.md`, then use `/build` to run or resume the developer and reviewer loop. Availability depends on your installed Claude Code version; restart the session if it does not discover new files.

`.claude/` (agents, rules and the `/build` command) is part of this repository. `CLAUDE.local.md` is personal and git-ignored, so a clone does not contain it.

Instructions and agent tool restrictions guide behavior; they are not a complete security boundary. Do not send sensitive content to a provider without appropriate approval.
