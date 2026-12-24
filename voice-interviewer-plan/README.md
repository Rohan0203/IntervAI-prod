# Production voice interviewer: workplan

Status: **in progress**. See the [backlog](./TICKETS.md) for ticket status.

## Start here

- [Ticket backlog](./TICKETS.md): vertical slices, prerequisites, acceptance criteria, tests, and learning goals.
- [Ticket review template](./TICKET-REVIEW-TEMPLATE.md): what we document and review after each ticket.
- [Original product research](../voice-interviewer-research.md): interview design, voice architecture, safeguards, and evidence.

This is a fresh application. It must not depend on or be derived from an earlier application.

## What we are building

An AI interviewer conducts an adaptive, voice-first conversation using an approved, job-specific interview plan. It can ask follow-ups without a fixed question count or predetermined mix of question types. It tracks interview evidence, communicates uncertainty, and produces a draft for authorized human review. Human experts define job-related criteria; the system does not autonomously make employment decisions.

The research and stack choices are starting hypotheses, not a production approval or evidence of assessment validity. Build with synthetic or explicitly approved data until the complete data path and intended use are approved.

## Working agreement: one ticket at a time

For **every implementation ticket**, including spikes and infrastructure:

1. Confirm the ticket, prerequisites, scope and expected tests. If an unresolved choice materially changes behavior or scope, ask before implementing.
2. Research only what is needed; write a focused failing test or evaluation before behavior changes when practical. Keep test cases representative rather than testing implementation trivia.
3. Implement the smallest cohesive solution. Follow existing patterns; keep dependencies, modules, interfaces and configuration minimal. Avoid premature multi-agent systems and unnecessary abstractions.
4. Run relevant tests and evaluations, inspect the outcome, and document failures or limitations honestly. Never claim a model or behavior was verified if it was not.
5. Complete a ticket review using [the template](./TICKET-REVIEW-TEMPLATE.md): the problem, concepts, approach, code walkthrough, tests/results, alternatives, trade-offs, limitations, and an interview-ready explanation.
6. A separate reviewer agent, with fresh context, re-runs the checks and accepts the ticket or sends it back. The project owner delegated this approval on 2026-12-23. Address review feedback within the current ticket.
7. Only after an ACCEPT verdict, mark the ticket accepted, record it as agent review under delegation with the date, commit locally and choose the next ready ticket. If tests are blocked, state why; a blocked ticket is recorded as blocked, not accepted.

Record honest learning notes: distinguish implemented facts from theory and future ideas, cite external sources where needed, do not claim outcomes we did not measure, and avoid confidential employee data in examples. These notes should help explain the project in an interview without exposing company data.

**Review is separate from product approvals.** Reviewer acceptance advances the ticket workflow; production deployment additionally requires the security, privacy, HR/legal, accessibility and operational gates described in the backlog.

## Engineering principles

- **Test-driven, vertical, observable:** each slice delivers a small working outcome, with deterministic tests plus task-specific evaluations where appropriate.
- **Clean and deep modules:** expose a small interface with clear invariants, error behavior, and configuration. Put complexity behind that interface so callers and tests exercise the same behavior.
- **Actual seams, not hypothetical frameworks:** where behavior genuinely varies, inject dependencies. A production adapter plus a test fake is a real seam. Do not invent provider plugins or abstractions for scenarios we cannot yet test.
- **Speech is replaceable but not interchangeable by magic:** configure streaming STT, TTS, text reasoning and integrated speech-to-speech separately. Preserve their capability differences; reject unsupported combinations explicitly. Realtime speech-to-speech is not forced through an STT/TTS-shaped interface.
- **Experiment without redesigning:** select an implemented, approved provider and model/deployment/voice per environment or test run, without editing interview logic. New providers still require adapters and contract tests; compare them using the same cases. Initially select a configuration when a session starts, not mid-turn.
- **No silent fallbacks:** surface incomplete transcripts, provider failures, missing evidence and uncertain assessment. A provider fallback requires an explicitly approved configuration, visible telemetry, user-safe recovery and no replayed or duplicated speech without a deliberate policy.
- **Evidence and safety:** use job-related evidence, least privilege and human review. Do not infer skill from accent, voice or emotional cues; do not accuse employees of cheating.
- **Privacy by design:** synthetic fixtures by default; no sensitive content in logs, traces, repository, external evaluation tools or recorded audio without explicit approval.

## Architecture and provisional choices

```text
Reviewed job context -> interview plan -> adaptive interviewer
                                             |
Browser <-> voice transport <-> speech runtime + authorized tools
                                             |
                            session state -> evidence -> reviewable report

Evaluation harness -> cases -> actual modules -> checks / human review -> report
```

| Choice | Proposed starting point | What remains to decide |
|---|---|---|
| Application | Python; FastAPI for the backend when an actual interface is needed | Project location, packaging, deployment and company standards |
| Voice | Compare Azure Voice Live against Azure Speech STT + text model + TTS | Azure resource approval, region, availability, latency, quality and total cost |
| Runtime | Compare a direct integration and LiveKit spike | Supported plugins, deployment/data path, operational complexity |
| Orchestration | One interviewer; application-owned state; separate plan/report workflows | Adopt LangGraph only if durable workflow or review needs justify it |
| Model selection | Provider/model/voice specified in validated per-environment configuration | Approved deployment names, languages, feature support, fallback policies |
| Evaluation | Version-controlled test cases, deterministic checks and measured voice/model scenarios | LangSmith or other observability/eval tools only after data-handling approval |
| Retrieval | Start with directly supplied, reviewed role context | Compare retrieval only if corpus size or evidence needs justify it |
| Persistence | Start with test doubles; use company-approved durable storage when needed | Storage choice, encryption, tenancy, retention and deletion |

No choice above licenses sending company content to a third party. Product docs describe capabilities, not a measured result for our use case.

### Source-backed voice engineering notes

- [Azure Speech-to-text](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-to-text) documents streaming interim results and phrase lists. Evaluate recognized job terminology and final-versus-interim handling; don't treat an interim transcript as confirmed evidence.
- [Azure Text-to-speech](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/text-to-speech) documents voices and language/locale options. Verify the approved combination rather than assuming any voice works in every region.
- [LiveKit turn detection](https://docs.livekit.io/agents/logic/turns/) distinguishes voice activity detection, end-of-turn detection and interruptions. Tests must cover pauses, backchannels and barge-in, not merely text correctness.
- [LiveKit fallback guidance](https://docs.livekit.io/agents/logic/fallback-strategies/) notes that some TTS fallbacks replay a turn after partial playback, so the listener may hear the beginning twice. A generic retry is therefore not automatically safe.
- [OpenAI's voice guide](https://developers.openai.com/api/docs/guides/voice-agents) distinguishes realtime and chained designs and recommends measuring useful audio timing and task outcomes separately. Compare the architectures on identical scenarios before choosing.
- [LangSmith's evaluation guidance](https://docs.langchain.com/langsmith/evaluation-concepts) distinguishes offline examples from online production monitoring. Either can expose sensitive information and requires an approved data path.

## Vertical delivery order

| Vertical | Demonstrable outcome | Tickets | Release gate |
|---|---|---|---|
| **V0: framing and foundation** | Agreed use and risks, runnable minimal project, repeatable tests and first synthetic cases | V0-01 to V0-04 | Open decisions explicit; approved synthetic-data scope |
| **V1: text-first interview** | Reviewed plan -> adaptive text exchange -> evidence-linked draft, evaluated end-to-end | V1-01 to V1-07 | Human-reviewed examples, real-model baseline or explicit blocker, no unsupported evidence, user approval per ticket |
| **V2: speech experiments** | Reproducible audio baseline and comparison of separately replaceable STT/TTS versus realtime voice | V2-01 to V2-06 | Capability/region checks, comparable measurements, explicit architecture decision |
| **V3: integrated interview** | Authorized user experiences a recoverable, observable voice interview with reviewed output | V3-01 to V3-06 | Full-flow tests, accessibility checks, security review and evals |
| **V4: production readiness** | Operable, monitored and reviewed system ready for a controlled rollout decision or a separately gated public demo | V4-01 to V4-06 | Applicable security, privacy, operational and product approvals; see each release gate |

The tickets are numbered for navigation, not a promise of implementation order. Use the explicit prerequisite graph in the backlog and obtain reviewer acceptance after each ticket. Later tickets may be split when implementation reveals a smaller safe step.

## Measurement and gates

Each ticket defines tests and an observable outcome. Exact quality, latency, cost and fairness targets are **not yet agreed**: first collect baseline measurements, then obtain stakeholder approval for release thresholds. Every evaluation report must show dataset and configuration versions, sample size, failures, and run status; separate infrastructure errors from actual agent failures.

Minimum non-negotiable checks include authorization, no fabricated evidence citations, schema and lifecycle validation, and no secret/raw employee content leakage. A passing average score cannot override a critical failure. Voice comparisons hold scenarios, audio, timing method and evaluation criteria constant, measure first **useful** audio (not just filler), and report p50/p95 with sample size.

Fake-driven tests demonstrate application behavior, not real-model quality. Record live-provider tests as passed, failed, skipped or blocked, and never present a skipped run as evidence. If a candidate or capability is unavailable, the user may approve a documented choice to proceed with a measured alternative; it is not a completed comparison or a waiver of production gates.

Production gates are substantive: a functional prototype alone does not establish fairness, legal compliance, security, or production fitness.

A public demo is a separate, explicitly non-consequential release: it must not accept real employee data by default or be represented as an approved employment assessment. It needs its own security, abuse, privacy and spending controls, even if it is not an employee pilot. See V4-06.

## Key decisions still open

V0-01 must record these before any real data or consequential assessment:

1. Is this practice, development feedback, internal selection, or another use? Who makes decisions and what are the consequences?
2. Intended users, jurisdictions, languages and accessibility/accommodation routes.
3. Approved Azure resources/models, region and processing scope; speech and model services may have different scopes.
4. Data classification, recording/transcript permissions, retention/deletion, reviewer access, and telemetry restrictions.
5. Owners for interview/rubric validation, security/privacy, legal/HR and operations.
6. Source repository and the new application's location; this plan is not the application scaffold.

If answers are unavailable, continue only with synthetic cases and explicitly non-consequential experiments. Do not turn assumptions into requirements.
