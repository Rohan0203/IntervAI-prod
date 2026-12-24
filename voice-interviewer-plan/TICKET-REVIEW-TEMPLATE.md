# Ticket review and learning record

Make one review record **after implementing each ticket**, in the new application's documentation or another agreed project location. Do not create speculative completion records. The review should be readable by the project owner and useful for interview preparation without exposing company information.

## Ticket: `<ID> - <title>`

- **Status:** implemented / blocked / awaiting review / accepted.
- **Prerequisites and scope:** what this ticket includes and excludes.
- **Problem:** what capability or failure we addressed and why it matters.
- **Concepts:** explain the underlying idea in plain language; cite relevant primary sources where useful.
- **Approach:** what we built, its public interface and how data flows. Explain failure and uncertainty behavior.
- **Code walkthrough:** link the important files and symbols in recommended reading order; explain the key decisions rather than narrating every line.
- **Tests and evaluations:** exact commands or reproducible steps, dataset/model/config version, observed result, sample size if applicable, and remaining gaps. Never say a test passed unless it actually ran.
- **Alternatives and trade-offs:** why this design was selected, what we sacrificed, and when another approach would be better.
- **Security/privacy/accessibility:** what changed or is not yet addressed.
- **Limitations and follow-ups:** known risks, deferred work, and any changed dependencies.
- **Interview-ready explanation:** a short, truthful explanation of the problem, design, measurement and trade-offs using no sensitive data. Clearly distinguish prototype results from production outcomes.
- **Review questions:** the specific choices the user should inspect or decide.
- **Approval:** awaiting review / accepted by reviewer agent on `<date>` under the owner's delegation / approved by user on `<date>`; include feedback and follow-up decisions.

The reviewer agent decides acceptance (delegated by the owner on 2026-12-23). Decisions reserved for the owner are listed as owner actions, not assumed.
