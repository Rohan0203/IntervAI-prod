# V0-01 decision record: intended use and production constraints

Recorded: 2026-12-07. Status: **accepted by user on 2026-12-10**. Each item is **decided**, **open** or **n/a**. Open items are restrictions, not permissions: nothing here approves real data, external processing or deployment.

## Context

- **Decided:** built for an internal Cargill hackathon (EPAM teams), designed to production standards rather than as a throwaway proof of concept.
- **Decided:** timeline of 2-3 months from 2026-12-07 (roughly February to March 2027).
- **Open:** judging criteria; hackathon rules on accounts, providers, data and IP ownership.

## Purpose and modes

Three modes, with different consequences and rules. They share one interview engine; they differ in plan source, data and who sees feedback.

| Mode | Operator | Plan source | Feedback visible to | Consequence |
|---|---|---|---|---|
| **1. Applicant screening** | An organization | Org's role criteria | Org; applicant only if org allows | **High**: initial hiring filter |
| **2. Client-interview preparation** | A service organization, for its employees | Org's bank of questions previously asked by clients for a role | Org; employee only if org allows | Medium: may inform staffing |
| **3. Resume practice** | An individual | Their resume and target role | The individual | Low: practice only |

- **Decided:** target both a non-consequential public demo and organization use. The public demo uses mode 3 with synthetic or self-supplied data and must not be presented as an employment assessment.
- **Decided:** decision authority stays with humans in the organization. The system produces an evidence-linked draft; it does not accept, reject or rank applicants on its own.
- **Decided:** no automatic rejection. The system calculates a score with linked evidence for the organization to review; a human makes every screening decision. Automatic rejection may be reconsidered only after the application has been evaluated (V0-04 and later) and legal review is complete.
- **Decided:** scores are drafts, not validated measures, until evaluation establishes how well they agree with human reviewers. The interface must say so.

## Feedback visibility

- **Decided:** a per-organization setting controls whether candidates see feedback. Default **off** for modes 1 and 2; always **on** for mode 3.
- **Decided:** visibility is enforced by application code and authorization, not by model instructions.

## Users, jurisdictions, languages, accommodations

- **Decided:** open to anyone (public product), so users may be in any jurisdiction.
- **Decided:** English only for now.
- **Open:** supported jurisdictions; accommodation routes (e.g. text alternative to voice, extra time, human interviewer on request).

## Question retrieval (mode 2) and resumes (mode 3)

- **Decided (approach, to be validated):** questions are retrieved when the interview plan is built, not live during the conversation. Retrieval is filtered by organization and role in code; retrieved text is treated as data, never as instructions; every planned question keeps a link to its source. Begin with a small synthetic question file behind one interface; adopt vector search only when measured need justifies it (backlog C-01).
- **Decided:** resumes are personal data; synthetic resumes only until a data policy exists.
- **Open:** vector database choice; how organizations import and maintain question banks; whether client-sourced questions are confidential to the client.

## Data and recording policy

- **Decided:** synthetic data only until the items below are resolved.
- **Open:** data classification; whether audio is recorded or only transcripts kept; retention and deletion periods; who in an organization may review results; what telemetry may contain (default: no transcript or resume content in logs).

## Providers, processing regions and credits

- **Decided:** no provider account or credits are approved yet.
- **Open:** which accounts the hackathon provides and whether they may be used with synthetic data; processing and storage regions (model processing location may differ from storage location). Region choice is not needed until real user data is processed.
- **Restriction:** no external model or speech processing until a provider and its full data path are authorized; synthetic data alone does not authorize it.

## Legal, privacy and security ownership

- **Decided:** no internal sign-off is required for hackathon development with synthetic data. Owner of all items below: the project owner, until others are named.
- **Open, required before real applicants or employees use it:** legal review of mode 1. Recruitment AI is regulated in several places (examples to check, not legal advice: EU AI Act high-risk category for recruitment, New York City bias-audit rule for automated hiring tools, Illinois notice and consent for AI-analysed video interviews). Also privacy review (consent, retention, cross-border transfer), security review (tenant isolation, abuse, spending limits) and accessibility review.

## Needed backlog additions (applied 2026-12-23 as M-01 to M-05)

The owner approved adding these to the backlog on 2026-12-23:

1. Multiple organizations with isolated data (tenancy).
2. Question-bank import and retrieval for mode 2.
3. Resume intake and resume-to-plan workflow for mode 3.
4. Per-organization feedback visibility setting.
5. Mode selection and mode-specific rules.

## Unresolved questions

1. Hackathon judging criteria and rules on accounts, data and IP.
2. Provider accounts and regions.
3. Jurisdictions and accommodations for the first release.
4. Recording, retention and telemetry policy.
5. Legal, privacy, security and accessibility reviewers before real use.
6. Application repository and location (prerequisite for V0-02).
