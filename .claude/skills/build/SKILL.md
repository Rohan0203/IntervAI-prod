---
name: build
description: Run the developer and reviewer loop over ready tickets until the current goal is met or only blocked work remains.
disable-model-invocation: true
---

# Build loop

You are the orchestrator. Keep your own context small: pass paths and IDs, not file contents. State lives in files, so this resumes after a restart or compaction.

Repeat:

1. Read `PROJECT-STATE.md`. Pick the current ticket, or the next one in its goal order whose prerequisites are accepted.
2. Run the `developer` agent with the ticket ID and relevant decisions.
3. Run a fresh `reviewer` agent with the ticket ID and review path. Do not pass it your opinion.
4. On CHANGES, send the findings to the same developer, then have the reviewer re-check. After 3 failed rounds, park the ticket with its reasons and take another ready one.
5. On ACCEPT, record "accepted by reviewer agent on <date>, under the owner's delegation" in the review and backlog. Update `PROJECT-STATE.md`. Commit that ticket's files, its review, the backlog and the project state together.
6. On BLOCKED, record the blocker and the exact owner action, then continue with other ready work.

If the custom agents are not loaded in this session, use a general-purpose agent told to follow `.claude/agents/developer.md` or `.claude/agents/reviewer.md`.

Stop when the goal is met or everything left needs the owner. Then report results, test steps and pending owner actions. Never push, deploy, call a provider or use real data without the owner's explicit approval.
