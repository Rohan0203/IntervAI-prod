# Ticket backlog: voice interviewer

Status: V0-01 **accepted** 2026-12-10 ([decision record](./decisions/V0-01-intended-use.md), [review](./reviews/V0-01-review.md)); V0-02 **accepted** 2026-12-10 ([review](./reviews/V0-02-review.md)); V0-03 **accepted by reviewer agent** 2026-12-23 ([review](./reviews/V0-03-review.md)); every other ticket **pending** unless its own status line says otherwise. This backlog is a plan, not completed work. The workflow and approval rule are in [README](./README.md); every implementation ticket also produces a review using the [review template](./TICKET-REVIEW-TEMPLATE.md).

## How to read the tickets

- **Depends** lists hard prerequisites, not every helpful earlier activity. All referenced tickets must be accepted before implementation unless an explicit "or" offers alternatives or the user approves a recorded plan change. Read-only research and planning may occur independently.
- **Done** is an observable acceptance criterion. **Checks** identifies tests/evaluations and the artifact used to verify it. Each ticket also inherits the documentation and approval steps.
- **Learn** names concepts to explain in that ticket's review; it is not a request for speculative claims or unnecessary code.
- The order inside a vertical is suggested. Explicit dependencies govern readiness. Stages are review gates. Ticket approval is delegated to the reviewer agent (owner decision, 2026-12-23).
- Preserve the ability to handle an incomplete/failed experiment: report a blocked provider, missing permission or missing baseline rather than inventing results.
- A large ticket may be split into smaller independently reviewable tickets with updated dependencies, without relaxing its acceptance criteria. Fake-only tests do not establish real-model quality.

## V0 - Framing, tests and a safe starting point

**Vertical outcome:** a minimal, reproducible project and synthetic evaluation cases, with real-data use and employment impact explicitly unresolved or approved.

### V0-01 - Define intended use and production constraints

**Status:** accepted 2026-12-10.  
**Depends:** none.  
**Problem:** interview design, legal controls and data handling depend on what the system is used for.  
**Done:** record purpose and consequences, roles, jurisdictions, languages, accommodations, decision authority, data/recording policy, approved processing regions, owners, and unresolved questions. Distinguish a non-consequential public demo from an employee pilot, and identify whether cloud credits and provider use are authorized. If unknown, mark them open and restrict experiments to synthetic data; synthetic data alone does not approve external processing.  
**Checks:** user reviews the decision record; HR/legal/privacy/security ownership and real-data restrictions are explicit, not assumed.  
**Learn:** assessment vs practice; human oversight; model processing vs storage region.

### V0-02 - Scaffold the minimal new application

**Status:** accepted 2026-12-10; implemented in `voice-interviewer/`.  
**Depends:** V0-01; confirm app location and repository.  
**Problem:** development needs an isolated, reproducible, understandable foundation.  
**Done:** create the smallest Python project, dependency manifest, local configuration example without credentials, test command and project overview. Include the ticket approval and review rule in project documentation. No production service or UI is required yet.  
**Checks:** clean setup instructions work, a smoke test runs without secrets/network, and the repository has no credentials; record exact commands.  
**Learn:** project layout, dependency isolation, configuration vs secret management.

### V0-03 - Synthetic scenario and evaluation contract

**Status:** accepted by reviewer agent 2026-12-23 ([review](./reviews/V0-03-review.md)).  
**Depends:** V0-01, V0-02.  
**Problem:** model outputs vary and cannot be tested with only a happy path.  
**Done:** define a small versioned synthetic dataset format and a runnable eval entry point with input, expected behaviors/evidence, run metadata, and explicit pass/fail/error outcomes. Include cases for a clear answer, a vague answer, ambiguity, a correction and missing evidence.  
**Checks:** validate fixtures; a deliberately failing case reports failure and a broken setup reports error rather than success. Runs require no external model.  
**Learn:** examples and ground truth, deterministic checks vs behavioral evaluation, reproducibility.

### V0-04 - Human evaluation and target-setting protocol

**Status:** accepted by reviewer agent 2026-12-23 ([review](./reviews/V0-04-review.md)).  
**Depends:** V0-01, V0-03.  
**Problem:** scores alone cannot establish interview quality or fairness.  
**Done:** document annotation instructions, independent reviewer and adjudication workflow, development/held-out split, representative scenario dimensions, baseline measurement and stakeholder-approved threshold procedure. Start with synthetic cases; document where external expertise is needed.  
**Checks:** reviewers can independently label sample cases and record disagreement; no invented numeric production target or unsupported fairness claim.  
**Learn:** inter-rater agreement, held-out tests, confidence intervals, limitations of LLM judges.

## V1 - Text-first interview and evidence

**Vertical outcome:** synthetic job context -> reviewed plan -> adaptive text conversation -> traceable draft, with tests for each seam and an end-to-end evaluation.

### V1-01 - Interview plan and evidence data model

**Status:** accepted by reviewer agent 2026-12-23 ([review](./reviews/V1-01-review.md)).  
**Depends:** V0-02, V0-03.  
**Problem:** an interviewer needs clear, reviewable role requirements and evidence.  
**Done:** define validated models for a versioned plan, competencies, source references, review status, session and transcript evidence; represent absent/ambiguous information explicitly. Do not prescribe question counts.  
**Checks:** tests reject invalid references/states and distinguish reviewed plans from unreviewed plans; round-trip a synthetic plan.  
**Learn:** domain models, invariants, evidence provenance.

### V1-02 - Job-context-to-plan workflow

**Status:** accepted by reviewer agent 2026-12-23 ([review](./reviews/V1-02-review.md)).  
**Depends:** V1-01, V1-03, V0-04.  
**Problem:** a JD needs conversion into an inspectable, job-specific assessment plan.  
**Done:** create a plan preparation module using synthetic JD text, source-linked competency suggestions and an explicit human-review step. Use a fake model adapter first; use an approved real adapter only when available.  
**Checks:** ambiguous/conflicting requirements remain flagged; source references validate; unreviewed plans cannot be treated as approved. Evaluate against reviewed synthetic examples.  
**Learn:** structured output validation, source grounding, human-in-the-loop, prompt injection.

### V1-03 - Model adapter and configurable reasoning

**Status:** accepted by reviewer agent 2026-12-23 ([review](./reviews/V1-03-review.md)).  
**Depends:** V0-02, V0-03.  
**Problem:** model calls must be testable and replaceable without spreading provider code through the domain.  
**Done:** define the smallest interface needed for text generation; provide a test fake and one real adapter if the provider is approved, with validated per-environment provider, model/deployment and timeout configuration. Keep secrets server-side; surface configuration and provider errors. If unavailable, record the blocker and implement only what can be verified without it. Do not claim compatibility with arbitrary providers.  
**Checks:** shared interface tests exercise the fake and any implemented adapter without requiring external access; missing/invalid configuration and timeout fail visibly; a live smoke test is optional here and its result or blocker is reported.  
**Learn:** dependency injection, adapter contracts, timeouts, reproducibility.

### V1-04 - Adaptive text interview

**Status:** accepted by reviewer agent 2026-12-24 ([review](./reviews/V1-04-review.md)).  
**Depends:** V1-01, V1-03.  
**Problem:** a role-aware interviewer needs to respond naturally without a fixed question script.  
**Done:** implement a single text interviewer that reads an approved plan and conversation, asks a relevant next question or follow-up, and can clarify or progress; selection is guided by available evidence and session policy, not hard-coded question-type quotas. Accept state as an input rather than requiring the later V1-05 store. Define limits for context, calls and session progression without imposing question-type quotas.  
**Checks:** scripted fake-driven tests cover clarification, strong/vague answers, irrelevant or unavailable evidence, and no fabricated tool success; compare synthetic conversations using the V0-03 contract.  
**Learn:** model-directed behavior vs application-owned policy, prompts, adaptive follow-ups.

### V1-05 - Session state and evidence recording

**Status:** accepted by reviewer agent 2026-12-24 ([review](./reviews/V1-05-review.md)).  
**Depends:** V1-01, V1-04.  
**Problem:** model context is not a trustworthy system of record.  
**Done:** maintain session lifecycle, competency progress and transcript-linked proposed evidence in an application-owned store; start with an in-memory adapter and ownership-aware interfaces.  
**Checks:** state transitions, missing or wrong transcript references, duplicate writes and cross-session attempts are tested; invalid actions fail visibly. Persistence across process restarts is deferred to V3-02.  
**Learn:** state machines, provenance, idempotency, domain authorization.

### V1-06 - Evidence-linked draft and text end-to-end eval

**Status:** accepted by reviewer agent 2026-12-24 ([review](./reviews/V1-06-review.md)).  
**Depends:** V1-02, V1-04, V1-05.  
**Problem:** reports must show what is supported and what remains unknown.  
**Done:** generate a draft that separates evidence, inference and gaps, includes valid transcript references, and explicitly requires human review. Exercise a synthetic plan-to-report text flow.  
**Checks:** invalid/invented references are rejected or marked for review; a missing answer stays missing; dataset-level report includes results and errors. No automatic employment decision.  
**Learn:** grounded summarization, validation vs semantic truth, end-to-end testing.

### V1-07 - Real-model text baseline

**Depends:** V1-06, V1-09, V0-04.  
**Problem:** a fake-driven flow cannot demonstrate actual interview or report quality.  
**Done:** using approved synthetic inputs and at least one approved, configured real text model, run the plan-to-report flow against versioned cases. Record prompts, model/deployment and settings, application and dataset versions, costs where available, and human-reviewed examples; identify omissions and unsupported observations. If access is unavailable, record the blocker and do not claim a baseline.  
**Checks:** distinguish passed, failed, skipped and infrastructure-error cases; check source and transcript references mechanically and assess their semantic support through human review. Document sample size and limitations; no fairness or production claim from a small synthetic run.  
**Learn:** nondeterminism, structured-output validation vs evidence faithfulness, baseline and regression analysis.

### V1-08 - Metrics and observability

**Status:** accepted by reviewer agent 2026-12-24 ([review](./reviews/V1-08-review.md)).  
**Depends:** V1-03, V1-06.  
**Problem:** the owner needs to see how the application and a chosen model perform, and compare runs.  
**Done:** record per-call latency, token usage where reported, errors and model/prompt/dataset versions; compute dataset accuracy and per-behavior results; show and compare runs locally in a viewer. No transcript, prompt or credential content is recorded by default, and nothing leaves the machine.  
**Checks:** metrics match known fake-driven runs including errors and missing token counts; a content-leak test passes; two runs can be compared.  
**Learn:** accuracy vs reliability metrics, percentiles, tracing, telemetry privacy.

### V1-09 - Runnable text interview and tester guide

**Status:** accepted by reviewer agent 2026-12-24 ([review](./reviews/V1-09-review.md)).  
**Depends:** V1-06, V1-08.  
**Problem:** the owner must be able to run and test the first version with their own approved model configuration.  
**Done:** provide commands to check configuration, prepare and approve a plan, hold a text interview and view the draft and metrics; run fully offline with a scripted demo and with a configured real model without code changes. Write a short tester guide with expected results and a sample conversation.  
**Checks:** the guide's offline steps are executed exactly as written; missing or invalid provider configuration gives a clear error; demo output is labelled as scripted.  
**Learn:** user acceptance testing, configuration at the edge.

## V2 - Speech models, audio and comparison

**Vertical outcome:** independently test streaming speech modules and the integrated realtime alternative on comparable scenarios; make a documented, measured decision.

### V2-01 - Voice evaluation dataset and timing specification

**Depends:** V0-03, V0-04.  
**Problem:** text-only tests miss timing, recognition and interruption problems.  
**Done:** define synthetic audio cases with reference text/events and a reproducible timing protocol covering normal speech, deliberate pauses, corrections, barge-in, technical terms and a provider failure. Define consent/approval rules before using human recordings.  
**Checks:** a fixture-level replay test verifies event order and timing calculations using known events; real first-useful-audio measurements occur with a working voice flow. Broken/incomplete audio is reported as an error.  
**Learn:** streaming vs batches, timing provenance, WER limitations and keyword accuracy.

### V2-02 - Streaming STT seam and first adapter

**Depends:** V2-01, V0-02.  
**Problem:** different STT implementations must be selectable without hiding differences in behavior.  
**Done:** specify a minimal streaming STT interface with audio format, lifecycle, interim/final results, timestamps where supported, cancellation, capabilities and explicit errors; implement a fake and one approved Azure Speech adapter. Validated configuration selects the implemented provider and its supported model/deployment and language without interview-logic edits; reject unsupported settings. If provider access is unavailable, record a blocker rather than treating the fake as the real adapter.  
**Checks:** contract tests cover final vs interim results, cancellation, empty audio, provider failure and unsupported format/language; optional live synthetic-audio smoke test records its result or blocker.  
**Learn:** audio encodings and sampling, streaming recognition, partial results, confidence limitations.

### V2-03 - Streaming TTS seam and first adapter

**Depends:** V2-01, V0-02.  
**Problem:** output voices and TTS models need to be switchable and responsive.  
**Done:** define a small TTS streaming interface for text, voice/language, audio format, cancellation, capabilities and errors; implement a fake and one approved Azure Speech adapter. Provider, supported voice/model and language are validated configuration, not domain logic. If provider access is unavailable, record a blocker rather than treating the fake as the real adapter.  
**Checks:** contract tests cover audio chunks/order, cancellation, unsupported voice and failure after partial output; a live synthetic smoke test is optional and records its result or blocker.  
**Learn:** speech synthesis, streaming playback, partial output and interruption.

### V2-04 - Chained voice slice and turn handling

**Depends:** V1-04, V2-02, V2-03.  
**Problem:** an actual voice conversation must coordinate STT, reasoning and TTS while respecting turn-taking.  
**Done:** connect the adapters to a minimal test driver with configurable voice activity/end-of-turn policy and barge-in; distinguish partial transcripts from committed conversation turns. Cancel stale generation/playback when interrupted, without recording unspoken output as delivered.  
**Checks:** replay synthetic audio and fake events to confirm pauses are not immediately treated as completion, interrupting speech cancels output, late events cannot resume stale playback, and recognition failure remains visible. Report measured timing without claiming production readiness.  
**Learn:** VAD vs semantic end-of-turn, backchannels, cancellation and latency.

### V2-05 - Integrated realtime voice spike

**Depends:** V2-01, V1-01, V1-03.  
**Problem:** a direct speech-to-speech model offers a different interaction and cannot be treated as separate STT/TTS.  
**Done:** build an isolated, synthetic-data experiment using an approved Azure realtime capability if available; expose an explicit realtime-session seam rather than forcing it through the chained STT/TTS interface. Capture the same observable outcomes as V2-04.  
**Checks:** report supported/unsupported capabilities, transcript availability, interruption, cancellation and failure behavior; if unavailable, record the blocker rather than simulate a provider success. With user approval, close the spike as an explicitly blocked experiment so V2-06 can consider a measured chained-only choice.  
**Learn:** realtime audio, transport, full duplex vs turn-based pipelines, capability mismatch.

### V2-06 - Controlled voice comparison and selection

**Depends:** V2-04, V2-05, V1-07, V0-04.  
**Problem:** vendor claims are not evidence of which setup fits this interview.  
**Done:** run available approved real configurations against the same applicable synthetic cases; compare recognition/technical-term fidelity, interruptions, naturalness via human review, task behavior, p50/p95 first useful audio, sample size, error rate and estimated/observed cost. Record provider/model/region/config versions, timing boundaries and unavailable metrics. If realtime is blocked, the user may explicitly approve proceeding with the measured chained option; label the selection provisional and the comparison incomplete.  
**Checks:** reports separate infrastructure errors from failed scenarios and unavailable capabilities; results and limitations are reproducible; no fake-only measurements are presented as provider performance. Selection requires user approval and company controls. No unsupported claim of statistical significance.  
**Learn:** benchmark design, paired comparisons, latency distributions, cost/quality trade-offs.

## V3 - Integrated, controlled interview experience

**Vertical outcome:** a user can start an authorized, recoverable voice interview, interact naturally, and receive a reviewable report; synthetic data until approvals are in place.

### V3-01 - Session and tool authorization

**Depends:** V0-01, V1-05.  
**Problem:** a participant and the agent must not read or modify another employee's session.  
**Done:** define identities and session ownership enforcement at backend/tool seams with least-privilege operations. Integrate the actual company SSO only when approved; otherwise use a clearly non-production test identity adapter.  
**Checks:** anonymous and cross-user requests are denied; tool inputs are validated; logs contain no secrets or transcripts by default.  
**Learn:** authentication vs authorization, least privilege, tenant/session isolation.

### V3-02 - Durable session and recovery

**Depends:** V1-05, V3-01.  
**Problem:** a process restart or network interruption must not corrupt interview state.  
**Done:** add an approved durable storage adapter with checkpoints, idempotent evidence writes, failure states and controlled resume from last confirmed progress. Select storage with company requirements; encrypt and scope data.  
**Checks:** restart/replay, repeated writes, interrupted answer and unauthorized restore tests pass; no inferred answer is created after a disconnect.  
**Learn:** durable state, at-least-once delivery, idempotency, recovery semantics.

### V3-03 - Browser voice experience

**Depends:** V2-06, V3-01.  
**Problem:** the employee needs an understandable, accessible way to participate.  
**Done:** deliver a minimal browser flow for session start, microphone permission, voice conversation, interruption, connection status, pause/end and accessible text/accommodation path as agreed in V0-01. Explain the AI interaction and the applicable recording/transcription practices before starting; use the selected transport after its data path is approved.  
**Checks:** exercise microphone denial, disconnect, keyboard use and caption/text fallback where supported; record accessibility review gaps against agreed criteria.  
**Learn:** WebRTC or chosen transport, browser permissions, accessibility and graceful degradation.

### V3-04 - End-to-end voice interview and evidence

**Depends:** V1-06, V2-06, V3-02, V3-03.  
**Problem:** individually working modules do not prove a complete interview works.  
**Done:** connect the approved plan, selected voice runtime, live interviewer, scoped tools, evidence store and human-review draft in one synthetic end-to-end flow. Capture provenance without default raw content logging.  
**Checks:** successful synthetic run, user correction, interruption, invalid tool action and missing evidence have verifiable final states; include audio/event traces when explicitly permitted.  
**Learn:** integration contracts, causal tracing, data lineage.

### V3-05 - Multiturn simulation and regression suite

**Depends:** V3-04, V0-04.  
**Problem:** a single demo misses the diversity of real conversations.  
**Done:** run versioned simulated multi-turn candidates and audio cases against the real flow; compare application outcomes, voice timing and human-reviewed interview quality. Add failure cases back to the suite.  
**Checks:** repeat runs, report sample sizes and failures, track model/prompt/config versions, and maintain held-out cases; calibration is measured before trusting an LLM judge.  
**Learn:** simulation limits, evaluation leakage, judge calibration, reproducibility.

### V3-06 - Review workflow and feedback loop

**Depends:** V3-04, V3-01.  
**Problem:** a draft report is not a validated employment decision.  
**Done:** provide an authorized reviewer flow to inspect original evidence, flag unsupported observations, correct or reject a draft and record review outcomes. Define participant escalation or correction routes with stakeholders.  
**Checks:** unauthorized reviewer denied; changes are attributable; unsupported citations cannot be silently accepted; no auto-decision or unsupported numeric rating.  
**Learn:** human oversight, audit trail, calibrated assessment and feedback.

## V4 - Production readiness and rollout

**Vertical outcome:** a production decision is supported by documented security, privacy, assessment, operations and reliability evidence; a pilot does not bypass those requirements.

### V4-01 - Data governance and security controls

**Depends:** V0-01, V3-04.  
**Problem:** voice and interview data are sensitive, and tools must not expand privileges.  
**Done:** document and implement approved data flows, encryption, key/secret management, storage isolation, retention/deletion, audit access and trace redaction; assess prompt injection and provider/subprocessor boundaries.  
**Checks:** access/isolation, deletion and redaction tests; security/privacy owners review the actual architecture and third-party data handling.  
**Learn:** data lifecycle, threat modeling, prompt injection, supply-chain and secret management.

### V4-02 - Reliability, fallback and load

**Depends:** V2-06, V3-04.  
**Problem:** outages, scaling and partial audio must not create misleading or repeated interview events.  
**Done:** define timeouts, bounded retries, observable provider failures, explicit approved fallback/recovery policies, kill switch and load/capacity plan. Fallback is optional until a second approved adapter exists.  
**Checks:** inject disconnects, slow model, partial TTS playback, repeated tool calls and unavailable providers; verify no hidden switch, uncontrolled replay or duplicated evidence; record concurrency and latency.  
**Learn:** backpressure, circuit breaking, replay semantics, failure budgets.

### V4-03 - Observability and operations

**Depends:** V3-04, V4-01.  
**Problem:** production issues require actionable evidence without exposing employee content.  
**Done:** add approved metrics/traces, operational dashboards, alerts, runbooks, cost monitoring and versioned prompt/model change records. Consider LangSmith only when its deployment and data path are approved.  
**Checks:** test alerts for failures/latency; verify trace correlation and redaction; exercise a documented incident and rollback procedure.  
**Learn:** traces/spans, SLIs/SLOs, privacy-aware monitoring, release management.

### V4-04 - Assessment, accessibility and fairness validation

**Depends:** V3-05, V3-06, V4-01.  
**Problem:** a technically functional interviewer may still be invalid or inequitable.  
**Done:** experts review job-related rubrics, comparable adaptive coverage, reviewer agreement, accommodations, permitted subgroup analyses, intended-use and jurisdiction-specific controls. Record findings, limitations and decision owners.  
**Checks:** held-out, human-reviewed evidence with sample sizes and unresolved issues; accessibility and HR/legal/privacy approvals recorded. No assumption that synthetic tests prove fairness or compliance.  
**Learn:** measurement validity, rater calibration, accessibility, disparate outcomes and uncertainty.

### V4-05 - Controlled pilot decision and release

**Depends:** V4-01, V4-02, V4-03, V4-04.  
**Problem:** a small trial still affects real people and requires operational control.  
**Done:** create rollout scope, participant communications, escalation, human oversight, monitoring, stop criteria, rollback and named approvals; run only after the user and company stakeholders approve.  
**Checks:** verify all release gates, demonstrate rollback/incident procedures, record approvals and a pilot go/no-go. User approval of a ticket alone is not company production approval.  
**Learn:** progressive delivery, risk acceptance, incident response and operational ownership.

### V4-06 - Public demo release gate

**Depends:** V3-04, V4-01, V4-02, V4-03, V0-01.  
**Problem:** publishing a prototype invites untrusted users, unpredictable usage and potential accidental submission of sensitive data.  
**Done:** define a non-consequential demonstration with synthetic or explicitly approved examples, clear AI/data-use disclosures and a warning not to submit personal or confidential information. Implement an approved deployment with server-side secrets, input and session limits, abuse protection, bounded provider usage, retention/deletion and an operator-controlled shutdown. Record applicable hosting, provider, account and company approvals. This is not authorization for an employee assessment or pilot.  
**Checks:** verify the deployed flow, secret exposure, unauthorized access, rate and session limits, provider failure, deletion, cost monitoring and shutdown; state what protections cannot guarantee. Obtain an explicit demo go/no-go.  
**Learn:** public threat surface, cost controls, data minimization, deployment and operational limits.

## M - Modes and organizations

Added 2026-12-23 with owner approval, from the V0-01 decision record. Not part of the first stable version.

### M-01 - Mode selection and mode-specific rules

**Depends:** V1-06.  
**Done:** select screening, client preparation or resume practice when a session is created; enforce each mode's plan source, feedback default and consequence notice in application code.  
**Checks:** a mode cannot use another mode's rules; an unknown mode is rejected; every mode has evaluation cases.  
**Learn:** policy as code vs prompt instructions.

### M-02 - Question bank import and retrieval

**Depends:** M-01, V1-02.  
**Done:** import a synthetic question file, filter by organization and role in code when the plan is built, and link every planned question to its source. No vector search unless C-01 justifies it.  
**Checks:** questions from another organization never appear; malformed files report every problem; retrieved text is treated as data.  
**Learn:** scoped retrieval, provenance, prompt injection.

### M-03 - Resume intake and resume-to-plan

**Depends:** M-01, V1-02.  
**Done:** turn a synthetic resume and target role into a source-linked practice plan. Real resumes stay prohibited until a data policy exists.  
**Checks:** claims link to resume text; missing or conflicting details are flagged; instructions embedded in a resume are not followed.  
**Learn:** personal data handling, untrusted input.

### M-04 - Organizations and data isolation

**Depends:** V3-01, V3-02.  
**Done:** scope plans, sessions, question banks and drafts to one organization at the storage and authorization seams.  
**Checks:** cross-organization reads, writes and identifier guessing are denied.  
**Learn:** multi-tenancy, defence in depth.

### M-05 - Feedback visibility setting

**Depends:** M-01, M-04, V3-06.  
**Done:** a per-organization setting controls candidate access to feedback: off by default for screening and client preparation, always on for resume practice.  
**Checks:** authorization, not the model, enforces the setting; changes are attributable.  
**Learn:** authorization vs presentation.

## Conditional research tickets

These are not mandatory in the initial slice; only begin when their trigger is met and the user approves a ticket.

### C-01 - Compare direct context with retrieval

**Trigger:** approved context is too large or difficult to scope directly, or measured evals show a need.  
**Depends:** V1-06, V0-04.  
**Problem:** large collections of approved role information may not fit safely or efficiently in direct context.  
**Done:** compare direct reviewed-plan context vs keyword/vector/hybrid retrieval on the same human-labeled dataset; consider Qdrant or company-approved alternatives. Preserve authorization and source/version evidence; pick only if it improves the measured task.  
**Checks:** retrieval quality, grounded interview outcomes, latency, cost and isolation are reported; unavailable or irrelevant context remains explicit.  
**Learn:** embeddings, chunking, hybrid search, recall/ranking and retrieval leakage.

### C-02 - Experiment with a second speech provider

**Trigger:** the user wants to evaluate another STT or TTS provider/model, including an approved local model, or a portability requirement justifies it.  
**Depends:** V0-01, V2-01, and V2-02 for STT or V2-03 for TTS.  
**Problem:** development experiments need a practical way to compare alternatives without rewriting interview logic.  
**Done:** add one selected adapter with validated configuration and run the same relevant contract tests and synthetic scenarios. Document provider/model versions, license, processing location, resource requirements, supported capabilities, measured quality, latency and cost where available. External processing requires approval even for synthetic data. Select the adapter before starting a session; do not enable automatic failover.  
**Checks:** changing configuration selects the implemented adapter without changing domain logic; unsupported combinations and provider failures are visible; no data is sent to an unapproved provider. Missing hardware or access is recorded as a blocker.  
**Learn:** contract testing, local inference vs hosted APIs, licensing, portability vs semantic differences.

### C-03 - Evaluate approved speech fallback

**Trigger:** an approved operational requirement needs provider redundancy and a second suitable adapter exists.  
**Depends:** C-02, V4-01, V4-02.  
**Problem:** changing providers after partial audio can duplicate output, lose context or move data to an unapproved destination.  
**Done:** evaluate and, only if approved, implement an explicit fallback and recovery policy for a selected failure mode, including permitted data paths and participant-visible behavior.  
**Checks:** simulate failures before and after partial playback; verify no hidden switch, unapproved transfer, duplicated speech or evidence, and record cases requiring a restart or human intervention.  
**Learn:** failover, partial replay, consent and recovery trade-offs.

## Dependency and critical-path overview

| Outcome | Direct prerequisite tickets |
|---|---|
| Text interview and report, V1-06 | V1-02, V1-04, V1-05 |
| Voice comparison, V2-06 | V2-04, V2-05, V1-07, V0-04 |
| Integrated voice flow, V3-04 | V1-06, V2-06, V3-02, V3-03 |
| Pilot decision, V4-05 | V4-01, V4-02, V4-03, V4-04 |
| Public demo decision, V4-06 | V3-04, V4-01, V4-02, V4-03, V0-01 |

This table highlights milestones, not the full graph. The prerequisites on each ticket are authoritative.

## First proposed ticket

Start with **V0-01**, after the user approves this plan. No code should be created as part of this planning request. The ticket captures the intended use and open constraints; it does not demand answers that are not yet available. This was completed on 2026-12-10.
