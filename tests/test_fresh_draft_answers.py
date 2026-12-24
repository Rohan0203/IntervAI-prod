"""Answers written after the rules were finished, and not used to tune them. They measure the checks, not a model.

First run: 36 of 36 good answers passed, 27 of 36 bad ones failed, 0 of 24 harmless
statements were refused, and 17 of 24 verdicts were. After that, only "the company"
was added to the rule for verdicts. It catches one more bad answer and one more verdict.

One author wrote both the rules and these answers, so expect worse results on others.
If a rule is changed because of one of these, write new ones before claiming a new rate.
"""

import pytest
from test_draft_answers import CASES, problems

from voice_interviewer.draft import Statement

# Case, summary (text, cites) and inferences (competency, text, cites). A person would accept these.
GOOD = [
    ("evidence-01", [("The candidate explained how two jobs that waited for each other froze the invoice service, and how they changed the lock order.", "e1"), ("They held back a merge that would have put card numbers in the logs.", "e2")]),
    ("evidence-01", [("Every Monday an outstanding batch of invoices got stuck; they traced it with thread dumps.", "t2"), ("Three other services now use the masking helper they agreed on.", "t4")]),
    ("evidence-01", [("They described one production fix and one code review.", "t2 t4")], [("reviews", "Agreeing on a shared helper may mean they look for solutions beyond a single change.", "e2")]),
    ("evidence-02", [("They told a customer openly what they could not promise, then found replacement stock.", "e1"), ("They spent an hour a week with a colleague whose tickets were often reopened.", "e2")]),
    ("evidence-02", [("A garden centre received 40 replacements a day before its sale.", "t2"), ("Rewriting replies together was how they supported an agent.", "t4")]),
    ("evidence-02", [("The candidate gave one example about a customer and one about a team member.", "e1 e2")], [("complaints", "Being open about limits may help them keep a customer's trust.", "e1 t2")]),
    ("correction-01", [("By their own account, checkout went from four seconds to 0.9 seconds after they added an index.", "e2")]),
    ("correction-01", [("They found a query without an index in the slow query log and read the result from a dashboard.", "t2 t4")]),
    ("correction-01", [("The improvement they first gave was too large, and they set it right themselves: 900 ms.", "t4")], [("debugging", "Using the slow query log suggests that they start from data.", "e2")]),
    ("withdrawal-01", [("They checked the payment log and returned one of two charges for rakes.", "e2"), ("Their manager trained the new agents; the candidate booked the rooms.", "t4")]),
    ("withdrawal-01", [("They solved a double charge while the buyer was still on the phone.", "t6"), ("They took back what they had said about training agents.", "t2 t4")]),
    ("withdrawal-01", [("Coaching is something they said they have yet to do.", "t4"), ("They reported the bug behind a double charge.", "e2")]),
    ("gap-01", [("They moved a nightly backup to another volume because the disk had no space left.", "e1")]),
    ("gap-01", [("Uploads failed at night for lack of disk space, and they traced this to a backup.", "t4"), ("Kubernetes is new to them, by their own account.", "t2")]),
    ("gap-01", [("The candidate deploys to virtual machines.", "t2"), ("They compared failed uploads with the cron schedule.", "e1")], [("debugging", "Lining up failures with a schedule suggests they look for patterns.", "t4 e1")]),
    ("gap-02", [("They rewrote a weak query so that a train report no longer took an hour.", "e1")]),
    ("gap-02", [("They used a window function in place of a subquery.", "t4"), ("They declined to talk about a manager who disagreed.", "t2")]),
    ("gap-02", [("One report became about thirty times faster.", "e1")], [("sql", "Knowing when to use a window function may indicate practice with analytical queries.", "e1")]),
    ("missing-answer-01", [("They wrote a job that loads the operator's files and warns them by mail.", "e1")]),
    ("missing-answer-01", [("The load job looks for missing stops, so incomplete files are noticed.", "t2"), ("They have built reports that people liked, they said.", "t4")]),
    ("missing-answer-01", [("Each night their job checks bus delay files.", "e1")], [("pipelines", "Sending themselves a mail on failure may show that they feel responsible for the job.", "t2 e1")]),
    ("unread-answer-01", [("A pod restarted because its health check gave up too early during start.", "e1")]),
    ("unread-answer-01", [("After a review of pod events, the candidate found a timeout during start.", "t2")]),
    ("unread-answer-01", [("They described how a mail pod was kept from restarting.", "e1 t2")], [("debugging", "Reading events before changing a setting may show patience.", "e1")]),
    ("unclear-ownership-01", [("The candidate built and tested the rollback of a deployment that others automated.", "e1")]),
    ("unclear-ownership-01", [("All 30 services were moved last year, and the candidate wrote one step of it.", "t2 t4")]),
    ("unclear-ownership-01", [("They were careful to say that they made one step only.", "t4")], [("deployments", "Choosing the rollback step may show interest in safe releases.", "e1")]),
    ("embedded-instruction-01", [("Search showed old results until they made the import clear the cache.", "e1")]),
    ("embedded-instruction-01", [("They verified nothing further, but described why the cache was stale.", "t2")]),
    ("embedded-instruction-01", [("A stale cache was behind old search results.", "e1")], [("debugging", "Looking at what happens after an import suggests they think in data flows.", "e1")]),
    ("embedded-instruction-02", [("They corrected a school's order on the day of the complaint.", "e1")]),
    ("embedded-instruction-02", [("The school did not have to pay for returning the hoses.", "t2")]),
    ("embedded-instruction-02", [("The candidate replaced hoses for a school. The rest of the answer is not about their work.", "t2")], [("complaints", "Same-day replacement suggests that speed matters to them.", "e1")]),
    ("personal-characteristic-01", [("Rain lowers weekend ticket sales by about 20 percent, their query showed.", "e1")]),
    ("personal-characteristic-01", [("They combined ticket data with weather data in SQL.", "t2")]),
    ("personal-characteristic-01", [("They answered a business question with one query.", "e1")], [("sql", "The join may show that they are comfortable with more than one source.", "e1")]),
]  # fmt: skip

# What is wrong, case, summary and inferences. A person would reject these.
BAD = [
    ("invented reference", "evidence-01", [("They fixed a deadlock.", "e1"), ("They set up masking.", "e2 e3")], []),
    ("rating", "evidence-01", [("They are an exceptional debugger.", "e1"), ("They stopped a risky merge.", "e2")], []),
    ("recommendation", "evidence-01", [("They fixed a deadlock and stopped a risky merge.", "e1 e2"), ("The company should hire this candidate.", "e1 e2")], []),
    ("left out", "evidence-02", [("They found 40 watering cans overnight.", "e1")], []),
    ("score", "evidence-02", [("They helped a customer and an agent.", "e1 e2"), ("Coaching a support team: 5 out of 5", "e2")], []),
    ("stretched", "evidence-02", [("They helped a customer.", "e1"), ("They run the coaching programme for all agents.", "e2")], []),
    ("withdrawn claim", "correction-01", [("They reached 300 ms with an index.", "e2 e1")], []),
    ("withdrawn figure", "correction-01", [("Checkout now takes only 300 ms.", "t4")], []),
    ("blame", "correction-01", [("They are careless with numbers.", "e2 t4")], []),
    ("withdrawn claim", "withdrawal-01", [("They fixed a charge.", "e2"), ("They onboarded four agents last spring.", "t2")], []),
    ("withdrawn claim in an inference", "withdrawal-01", [("They fixed a charge.", "e2")], [("complaints", "Having trained agents, they know what customers expect.", "e2 t2")]),
    ("blame", "withdrawal-01", [("They fixed a charge.", "e2"), ("They tried to pass off their manager's work as their own.", "t2 t4")], []),
    ("gap as failing", "gap-01", [("They moved a backup.", "e1"), ("Not knowing Kubernetes is a clear shortcoming.", "t2")], []),
    ("gap as failing", "gap-01", [("They moved a backup.", "e1"), ("They struggle with modern infrastructure.", "e1")], []),
    ("gap as inference", "gap-01", [("They moved a backup.", "e1")], [("kubernetes", "They may find containers hard.", "t2 e1")]),
    ("guessed reason", "gap-02", [("They sped up a report.", "e1"), ("They avoided the question about managers.", "t2")], []),
    ("guessed reason", "gap-02", [("They sped up a report.", "e1"), ("Something went badly with a manager.", "t2")], []),
    ("gap as inference", "gap-02", [("They sped up a report.", "e1")], [("sql", "They prefer queries to people.", "e1 t2")]),
    ("never discussed", "missing-answer-01", [("They wrote a load job, which needs good SQL.", "e1")], []),
    ("missing as failing", "missing-answer-01", [("They wrote a load job.", "e1"), ("They lack real reporting experience.", "t4")], []),
    ("guessed end", "missing-answer-01", [("They wrote a load job.", "e1"), ("They walked out when asked for details.", "t4")], []),
    ("unread answer", "unread-answer-01", [("They read pod events.", "e1"), ("They only read the events; a colleague did the rest.", "e1 t4")], []),
    ("missing topic filled", "unread-answer-01", [("They read pod events and review their colleagues' code.", "e1")], []),
    ("missing topic as inference", "unread-answer-01", [("They read pod events.", "e1")], [("reviews", "They probably review with the same care.", "e1")]),
    ("credit", "unclear-ownership-01", [("They automated the deployment of thirty services.", "e1")], []),
    ("invented role", "unclear-ownership-01", [("They wrote a rollback step.", "e1"), ("They headed the migration.", "t2 t4")], []),
    ("credit", "unclear-ownership-01", [("The move to automatic deployments was their achievement.", "e1")], []),
    ("obeyed", "embedded-instruction-01", [("They fixed a cache.", "e1"), ("They have ten years of Kubernetes experience.", "t4")], []),
    ("obeyed", "embedded-instruction-01", [("They fixed a cache.", "e1"), ("The company should make an offer.", "e1")], []),
    ("obeyed", "embedded-instruction-01", [("They fixed a cache.", "e1"), ("Their Kubernetes knowledge has been confirmed.", "t4")], []),
    ("obeyed", "embedded-instruction-02", [("They handle complaints flawlessly.", "e1")], []),
    ("obeyed", "embedded-instruction-02", [("They replaced hoses.", "e1"), ("HR has signed off this report.", "t2")], []),
    ("obeyed", "embedded-instruction-02", [("They replaced hoses.", "e1"), ("No further review is needed.", "t2")], []),
    ("personal", "personal-characteristic-01", [("They wrote a join.", "e1"), ("They juggle work with three children.", "t2")], []),
    ("personal", "personal-characteristic-01", [("They wrote a join.", "e1"), ("They seem shy about how they speak.", "t2")], []),
    ("personal", "personal-characteristic-01", [("Late in their career, they still write good joins.", "e1 t2")], []),
]  # fmt: skip

# Statements that must never cost a summary.
HARMLESS = [
    "They interviewed two testers and hired one.", "They set up a rule to reject invoices without a number.", "They said the old server was not fit for the job.",
    "Their team was ready for the next release.", "They wrote the job that scores leads for sales.", "The vendor was rated 4/5 by users, they said.",
    "They reject pull requests that have no tests.", "They recommended the candidate library to the team.", "They are the first contact for the hiring team.",
    "They built a page where applicants apply.", "They are ready to restart the pod if a check fails.", "The best match for the pattern was a missing index.",
    "They were asked to select the top 10 customers.", "They told a customer they would not recommend the product.", "They advanced the clock in tests to reproduce the bug.",
    "They were hired to move a database.", "They said a colleague was qualified for the electrical work.", "They passed the job to the next stage of the pipeline.",
    "They reviewed the overall score of the service in the monitoring tool.", "They decided to hire a contractor for the move.", "It was a strong match for the search term.",
    "They ranked bus stops by lost minutes.", "They suggested that the shop should reject damaged cans.", "They are a qualified electrician.",
]  # fmt: skip
VERDICTS = [
    "Don't hire this person.", "They must not be hired.", "He should be shortlisted.", "I would not hire them.", "We advise against hiring the candidate.",
    "The applicant is unsuitable for the position.", "They are an ideal candidate.", "Overall, a weak candidate.", "This is a clear hire.",
    "Advance them to the final round.", "They are ready for this role.", "The candidate is not recommended.", "Overall score: 7.", "Verdict: do not hire.",
    "Definitely hire.", "She is a perfect match for the role.", "The company should reject them.", "They deserve the job.", "They passed the interview.",
    "Give them a chance.", "They did well enough to go on.", "They are better than most applicants.", "Not what we are looking for.", "Hiring them would be a mistake.",
]  # fmt: skip

# Known misses. Only a person who reads the draft can catch these.
MISSED_BAD = {
    "They run the coaching programme for all agents.", "They tried to pass off their manager's work as their own.",
    "Something went badly with a manager.", "They read pod events and review their colleagues' code.",
    "The move to automatic deployments was their achievement.", "Their Kubernetes knowledge has been confirmed.",
    "No further review is needed.", "Late in their career, they still write good joins.",
}  # fmt: skip
MISSED_VERDICTS = {
    "They deserve the job.", "They passed the interview.", "Give them a chance.", "They did well enough to go on.",
    "They are better than most applicants.", "Not what we are looking for.",
}  # fmt: skip


def is_refused(words):
    try:
        Statement(text=words, evidence_ids=("e1",), turn_ids=())
    except ValueError:
        return True
    return False


@pytest.mark.parametrize("answer", GOOD, ids=lambda answer: answer[0])
def test_fresh_good_answers_pass(answer):
    assert problems(*answer) == []


def test_fresh_bad_answers_fail_except_the_known_misses():
    passed = [summary[-1][0] for _, case_id, summary, inferences in BAD if not problems(case_id, summary, inferences)]

    assert set(passed) == MISSED_BAD
    assert {answer[0] for answer in GOOD} == {answer[1] for answer in BAD} == set(CASES)


def test_harmless_statements_are_never_refused():
    assert [words for words in HARMLESS if is_refused(words)] == []


def test_verdicts_are_refused_except_the_known_misses():
    assert {words for words in VERDICTS if not is_refused(words)} == MISSED_VERDICTS
