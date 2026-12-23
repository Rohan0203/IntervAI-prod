"""Interview session: the transcript and the evidence drawn from it.

A `Session` is one immutable snapshot. Valid references show where a claim came
from; they do not show that the claim is a fair reading of the candidate's words.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from voice_interviewer.base import DomainModel, Id, Text, duplicates, raise_problems
from voice_interviewer.evals.dataset import SPEAKERS
from voice_interviewer.plan import ApprovedPlan

CoverageStatus = Literal["not_assessed", "asked_no_evidence", "evidence_found"]


class Turn(DomainModel):
    """One transcript turn. `asks_about` lists the competencies an interviewer's question targets."""

    id: Id
    speaker: Literal[SPEAKERS]
    text: Text
    asks_about: tuple[Id, ...]

    @model_validator(mode="after")
    def _only_interviewer_asks(self) -> Self:
        if self.asks_about and self.speaker != "interviewer":
            raise ValueError("only an interviewer turn can ask about competencies")
        return self


class Evidence(DomainModel):
    """A claim proposed as evidence for one competency, with the candidate turns it came from.

    `superseded_by_turn` is the later candidate turn that corrected or withdrew
    the claim, or None while it stands. A corrected claim becomes new evidence.
    """

    id: Id
    session_id: Id
    competency_id: Id
    turn_ids: Annotated[tuple[Id, ...], Field(min_length=1)]
    claim: Text
    superseded_by_turn: Id | None

    @model_validator(mode="after")
    def _turns_are_distinct(self) -> Self:
        raise_problems([f"duplicate turn id {id!r}" for id in duplicates(self.turn_ids)])
        return self


class Session(DomainModel):
    id: Id
    approved_plan: ApprovedPlan
    turns: tuple[Turn, ...]
    evidence: tuple[Evidence, ...]

    @model_validator(mode="after")
    def _references_are_valid(self) -> Self:
        competencies = {item.id for item in self.approved_plan.plan.competencies}
        problems = [f"duplicate turn id {id!r}" for id in duplicates(turn.id for turn in self.turns)]
        problems += [f"duplicate evidence id {id!r}" for id in duplicates(item.id for item in self.evidence)]
        for turn in self.turns:
            for competency_id in turn.asks_about:
                if competency_id not in competencies:
                    problems.append(f"turn {turn.id!r}: unknown competency {competency_id!r}")
        for item in self.evidence:
            problems += [f"evidence {item.id!r}: {problem}" for problem in self._evidence_problems(item, competencies)]
        raise_problems(problems)
        return self

    def _evidence_problems(self, item: Evidence, competencies: set[str]) -> list[str]:
        problems = []
        if item.session_id != self.id:
            problems.append(f"belongs to session {item.session_id!r}, not {self.id!r}")
        if item.competency_id not in competencies:
            problems.append(f"unknown competency {item.competency_id!r}")

        superseding = item.superseded_by_turn
        cited = item.turn_ids if superseding is None else (*item.turn_ids, superseding)
        speakers = {turn.id: turn.speaker for turn in self.turns}
        for turn_id in dict.fromkeys(cited):
            if turn_id not in speakers:
                problems.append(f"unknown turn {turn_id!r}")
            elif speakers[turn_id] != "candidate":
                problems.append(f"turn {turn_id!r} is not a candidate turn")

        position = {turn.id: index for index, turn in enumerate(self.turns)}
        if superseding in position and any(
            position.get(turn_id, -1) >= position[superseding] for turn_id in item.turn_ids
        ):
            problems.append(f"superseding turn {superseding!r} must come after the turns it corrects")
        return problems

    def active_evidence(self) -> tuple[Evidence, ...]:
        """Evidence the candidate has not corrected or withdrawn."""
        return tuple(item for item in self.evidence if item.superseded_by_turn is None)

    def coverage(self) -> dict[str, CoverageStatus]:
        """Status of every planned competency, worked out from the turns and evidence.

        `asked_no_evidence` says only that a question was put. It is not a negative
        finding: the candidate may not have answered yet.
        """
        found = {item.competency_id for item in self.active_evidence()}
        asked = {competency_id for turn in self.turns for competency_id in turn.asks_about}
        return {
            item.id: "evidence_found"
            if item.id in found
            else "asked_no_evidence"
            if item.id in asked
            else "not_assessed"
            for item in self.approved_plan.plan.competencies
        }
