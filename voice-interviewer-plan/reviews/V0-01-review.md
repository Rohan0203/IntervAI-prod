# Ticket review: V0-01 - Define intended use and production constraints

- **Status:** accepted.
- **Prerequisites and scope:** no prerequisites. Includes a decision record of intended use, modes, feedback visibility, data and provider restrictions, ownership and open questions. Excludes code, scaffolding, provider setup and backlog changes.
- **Problem:** interview design, legal controls and data handling depend on what the system is used for. Screening applicants carries far more risk than practice, so the use must be explicit before building.

## Concepts

- **Assessment vs practice:** an assessment influences a decision about a person (hiring, staffing); practice only informs the person themselves. Assessments need validated criteria, fairness checks, human review and legal compliance; practice needs far less. Mode 1 is an assessment, mode 2 can drift into one, mode 3 is practice.
- **Human oversight:** a person with authority reviews the evidence and makes the decision; the system drafts, it does not decide. This is recorded as the default for all modes.
- **Model processing vs storage region:** where a provider computes on the data can differ from where it is stored. Both matter for privacy rules; neither needs deciding until real data is processed.
- **Plan-time retrieval:** fetching questions before the interview rather than during it keeps voice turns fast, makes the plan reviewable and testable, and lets code enforce organization isolation.

## Approach

One document, [V0-01-intended-use.md](../decisions/V0-01-intended-use.md), records each required item as decided, open or n/a. Unknowns stay open and become restrictions: synthetic data only, no external processing until a provider path is authorized.

## Code walkthrough

No code. Reading order: Context, Purpose and modes, Feedback visibility, Data and providers, Legal ownership, Needed backlog additions.

## Tests and evaluations

- Checked each item in the ticket's Done criteria against the record: purpose and consequences, roles, jurisdictions, languages, accommodations, decision authority, data/recording policy, processing regions, owners, unresolved questions, demo vs pilot distinction, credits/provider authorization. All present with a status.
- Checked the files contain no secrets, personal details or employee content.
- The ticket's required check, user review of the record, is pending.

## Alternatives and trade-offs

- **Live retrieval during the interview** would allow more responsive question choice but adds latency and makes behaviour harder to test and audit. Kept as an option for later if plan-time retrieval proves too rigid.
- **One mode only** would shrink scope, but the user wants all three. They share one engine; the cost is mode-specific rules and tenancy, which the backlog does not yet cover.

## Security, privacy and accessibility

Synthetic data only. Tenant isolation, feedback visibility and telemetry restrictions are recorded as requirements. Accommodations are open.

## Limitations and follow-ups

- Legal statements are examples to check, not legal advice.
- The backlog needs additions (tenancy, question banks, resumes, feedback setting, modes); proposed separately for approval.
- V0-02 is blocked until the application repository and location are chosen.

## Interview-ready explanation

Before writing code, we recorded what the interviewer is for: screening applicants, preparing employees for client interviews, and individual resume practice. Because screening affects hiring, humans make all decisions, feedback visibility is controlled by each organization, and the system is built with synthetic data until legal, privacy and provider questions are answered. Questions from an organization's bank are retrieved when the interview plan is built, so the conversation stays fast and every question is traceable.

## Review questions

1. Should I propose the backlog additions now, before V0-02?
2. Which provider accounts does the hackathon provide?

## Approval

Approved by user on 2026-12-10. This approves the ticket workflow only; it does not approve real data, external processing or deployment.

Feedback received 2026-12-07 and applied to the decision record: the three modes and feedback rules confirmed; no automatic rejection, a score with evidence is calculated for human review until the application is evaluated; English only for now; timeline 2-3 months.
