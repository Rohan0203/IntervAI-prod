"""Label a dataset independently, measure agreement and adjudicate disagreements.

Usage (see docs/evaluation-protocol.md for the full workflow):
    python -m voice_interviewer.evals.labels sheet   --dataset D --out a.json
    python -m voice_interviewer.evals.labels check   --dataset D a.json
    python -m voice_interviewer.evals.labels compare --dataset D a.json b.json [--write-adjudication c.json]
    python -m voice_interviewer.evals.labels resolve --dataset D a.json b.json [--adjudication c.json]

Label and adjudication files are the generated sheets with the blanks filled in.
Only `resolve` shows what the dataset expects; everything before it is blind.
Exit code: 0 nothing left to do, 1 disagreements (`compare`) or cases that are
unresolved or differ from the dataset (`resolve`), 2 invalid input or unwritable output.
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from math import sqrt
from pathlib import Path

from voice_interviewer.evals.dataset import (
    ACTIONS,
    Case,
    Dataset,
    DatasetError,
    check_evidence,
    load_dataset,
    read_choice,
    read_field,
)
from voice_interviewer.evals.run import print_safe

UNSURE = "unsure"
LABEL_ACTIONS = (*ACTIONS, UNSURE)
KINDS = ("human", "ai", "synthetic")
# Below this, the report warns against interpreting the figures. It is a caution, not a quality target.
SMALL_SAMPLE = 30
BLANKS = {"next_action": "", "evidence_turns": [], "comment": ""}


class LabelError(ValueError):
    """Raised when label files cannot be read, are invalid or cannot be written."""


@dataclass(frozen=True)
class Label:
    next_action: str
    evidence_turns: tuple[str, ...]
    comment: str

    @property
    def answer(self) -> tuple[str, tuple[str, ...]]:
        return self.next_action, self.evidence_turns

    def __str__(self) -> str:
        return f"{self.next_action} {list(self.evidence_turns)}"


@dataclass(frozen=True)
class LabelSet:
    person: str
    kind: str
    labels: dict[str, Label]  # by item id


def item_id(dataset: Dataset, case: Case) -> str:
    """An opaque id, because case ids such as "vague-answer-01" give the answer away."""
    return hashlib.sha256(f"{dataset.name}/{case.id}".encode("utf-8", "backslashreplace")).hexdigest()[:10]


def blank_sheet(dataset: Dataset) -> dict:
    """A sheet to fill in. It never includes case ids, behaviors, notes or expectations."""
    items = [
        {
            "item": item_id(dataset, case),
            "mode": case.input.mode,
            "competency": case.input.competency,
            "turns": [asdict(turn) for turn in case.input.turns],
            **BLANKS,
        }
        for case in dataset.cases
    ]
    return {
        "instructions": f"Fill in reviewer (an alias), reviewer_kind ({', '.join(KINDS)}) and each item's next_action "
        f"({', '.join(LABEL_ACTIONS)}), evidence_turns and comment. Change nothing else.",
        "dataset": dataset.name,
        "dataset_version": dataset.version,
        "dataset_split": dataset.split,
        "reviewer": "",
        "reviewer_kind": "",
        "items": sorted(items, key=lambda item: item["item"]),
    }


def adjudication_sheet(dataset: Dataset, first: LabelSet, second: LabelSet) -> dict:
    """A sheet holding only the disputed items, with both labels. It has no expectations either."""
    blank = blank_sheet(dataset)
    disputed = disputes(first, second)
    items = [
        item
        | {
            "labels": [
                {**asdict(label), "evidence_turns": list(label.evidence_turns)}
                for label in (first.labels[item["item"]], second.labels[item["item"]])
            ]
        }
        for item in blank["items"]
        if item["item"] in disputed
    ]
    return {
        "instructions": f"Fill in adjudicator (an alias), adjudicator_kind ({', '.join(KINDS)}) and each item's final "
        f"next_action ({', '.join(LABEL_ACTIONS)}), evidence_turns and comment (the reason, required). "
        "Change nothing else.",
        "dataset": blank["dataset"],
        "dataset_version": blank["dataset_version"],
        "dataset_split": blank["dataset_split"],
        "reviewers": [first.person, second.person],
        "adjudicator": "",
        "adjudicator_kind": "",
        "items": items,
    }


def load_labels(path: Path, dataset: Dataset) -> LabelSet:
    return _load_filled(path, blank_sheet(dataset), dataset, role="reviewer")


def load_pair(paths: Sequence[Path], dataset: Dataset) -> tuple[LabelSet, LabelSet]:
    first, second = sorted((load_labels(path, dataset) for path in paths), key=lambda labels: labels.person)
    if first.person.casefold() == second.person.casefold():
        raise LabelError(f"agreement needs two different reviewers, but both files are from {first.person!r}")
    return first, second


def _load_filled(path: Path, blank: dict, dataset: Dataset, role: str) -> LabelSet:
    """Read a filled-in sheet, reporting every problem, including edits to anything but the blanks."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))  # Windows editors may add a byte order mark.
    except (OSError, ValueError, RecursionError) as error:
        raise LabelError(f"cannot read {path}: {error}") from error
    if not isinstance(raw, dict):
        raise LabelError(f"invalid labels {path}: file must be an object")

    fixed = [key for key in ("dataset", "dataset_version", "dataset_split", "reviewers") if key in blank]
    problems = [
        f"{key!r} is {raw.get(key)!r}, expected {blank[key]!r}; labels only apply to the sheet they were made for"
        for key in fixed
        if raw.get(key) != blank[key]
    ]
    person = read_field(raw, role, str, "file", problems)
    kind = read_choice(raw, f"{role}_kind", KINDS, "file", problems)
    blank_items = {item["item"]: item for item in blank["items"]}
    turns = {item_id(dataset, case): case.input.turns for case in dataset.cases}

    labels: dict[str, Label] = {}
    for index, raw_item in enumerate(read_field(raw, "items", list, "file", problems) or []):
        where = f"item[{index}]"
        if not isinstance(raw_item, dict):
            problems.append(f"{where}: must be an object")
            continue
        key = read_field(raw_item, "item", str, where, problems)
        if key is None:
            continue
        if key not in blank_items:
            problems.append(f"unknown item {key!r}")
            continue
        if key in labels:
            problems.append(f"duplicate item {key!r}")
            continue
        where = f"item {key!r}"
        for name, value in blank_items[key].items():
            if name not in BLANKS and raw_item.get(name) != value:
                problems.append(f"{where}: {name!r} was changed since the sheet was generated")
        labels[key] = _parse_label(raw_item, turns[key], where, problems, comment_required=role == "adjudicator")
    problems += [f"missing item {key!r}" for key in blank_items if key not in labels]

    if problems:
        raise LabelError(f"invalid labels {path}:\n- " + "\n- ".join(problems))
    return LabelSet(person.strip(), kind, labels)


def _parse_label(raw: dict, turns: tuple, where: str, problems: list[str], comment_required: bool) -> Label:
    action = read_choice(raw, "next_action", LABEL_ACTIONS, where, problems)
    evidence = read_field(raw, "evidence_turns", list, where, problems) or []
    check_evidence(action, evidence, turns, where, problems)
    comment = raw.get("comment", "")
    if not isinstance(comment, str):
        problems.append(f"{where}: 'comment' must be str")
    elif not comment.strip() and (comment_required or action == UNSURE):
        problems.append(f"{where}: 'comment' must explain the decision")
    return Label(action or "", tuple(sorted(str(turn_id) for turn_id in evidence)), str(comment))


def disputes(first: LabelSet, second: LabelSet) -> list[str]:
    """Items whose labels differ, or that either reviewer was unsure about."""
    return [
        key
        for key, label in first.labels.items()
        if label.answer != second.labels[key].answer or label.next_action == UNSURE
    ]


def cohens_kappa(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Agreement beyond chance. None when undefined: no pairs, or both always used one same label."""
    n = len(pairs)
    observed = n * sum(a == b for a, b in pairs)
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    chance = sum(count * second[label] for label, count in first.items())
    return None if chance == n * n else (observed - chance) / (n * n - chance)


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion; unlike the textbook formula it works for small n and 100%."""
    p = successes / n
    centre = p + z * z / (2 * n)
    margin = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    # Rounding can push the bounds just outside 0 to 1, which would print as "-0%".
    return max(0.0, (centre - margin) / scale), min(1.0, (centre + margin) / scale)


def agreement_lines(dataset: Dataset, first: LabelSet, second: LabelSet) -> list[str]:
    keys = first.labels.keys()
    pairs = [(first.labels[key], second.labels[key]) for key in keys]
    decided = [(a, b) for a, b in pairs if UNSURE not in (a.next_action, b.next_action)]
    actions = [(a.next_action, b.next_action) for a, b in decided]
    cited = [(a, b) for a, b in decided if a.next_action == b.next_action == "record_evidence"]
    n = len(decided)

    lines = [
        f"dataset={dataset.name} v{dataset.version} split={dataset.split} cases={len(pairs)}",
        f"reviewers: {first.person!r} ({first.kind}), {second.person!r} ({second.kind})",
    ]
    if {first.kind, second.kind} != {"human"}:
        lines.append("caution: not human agreement, because at least one label file is not human")
    if n:
        agreed = sum(a == b for a, b in actions)
        low, high = wilson_interval(agreed, n)
        lines.append(f"next_action: agreed on {agreed} of {n} ({agreed / n:.0%}, 95% interval {low:.0%} to {high:.0%})")
    else:
        lines.append("next_action: agreement undefined, because no case was decided by both reviewers")
    kappa = cohens_kappa(actions)
    if kappa is not None:
        lines.append(f"kappa: {kappa:.2f} (n={n})")
    elif n:
        lines.append(f"kappa: undefined (n={n}), because both reviewers gave every case the same single label")
    else:
        lines.append("kappa: undefined (n=0)")
    lines.append(
        f"evidence_turns: same turns on {sum(a.answer == b.answer for a, b in cited)} of {len(cited)} "
        "where both chose record_evidence"
    )
    lines.append(f"unsure: {len(pairs) - n} of {len(pairs)}, left out of the figures above")
    if n < SMALL_SAMPLE:
        lines.append(f"caution: {n} cases is too few to interpret these figures (fewer than {SMALL_SAMPLE})")
    return lines


def _sheet(args: argparse.Namespace, dataset: Dataset) -> int:
    _write_new(args.out, blank_sheet(dataset))
    print_safe(f"wrote {args.out}: {len(dataset.cases)} cases to label")
    return 0


def _check(args: argparse.Namespace, dataset: Dataset) -> int:
    labels = load_labels(args.labels, dataset)
    print_safe(f"valid: {len(labels.labels)} cases labelled by {labels.person!r} ({labels.kind})")
    return 0


def _compare(args: argparse.Namespace, dataset: Dataset) -> int:
    first, second = load_pair(args.labels, dataset)
    disputed = disputes(first, second)
    for line in agreement_lines(dataset, first, second):
        print_safe(line)
    print_safe(f"to adjudicate: {len(disputed)}")
    for key in disputed:
        print_safe(f"  {key}: {first.person!r} {first.labels[key]} | {second.person!r} {second.labels[key]}")
    if args.write_adjudication and disputed:
        _write_new(args.write_adjudication, adjudication_sheet(dataset, first, second))
        print_safe(f"wrote {args.write_adjudication}")
    elif args.write_adjudication:
        print_safe(f"{args.write_adjudication} was not written; run resolve without --adjudication")
    return 1 if disputed else 0


def _resolve(args: argparse.Namespace, dataset: Dataset) -> int:
    first, second = load_pair(args.labels, dataset)
    final = dict(first.labels)
    kinds = {first.kind, second.kind}
    disputed = disputes(first, second)
    if args.adjudication:
        sheet = adjudication_sheet(dataset, first, second)
        decision = _load_filled(args.adjudication, sheet, dataset, role="adjudicator")
        final |= decision.labels
        kinds.add(decision.kind)
    elif disputed:
        raise LabelError(f"{len(disputed)} cases need adjudication; pass the completed file with --adjudication")

    counts: Counter[str] = Counter()
    for case in dataset.cases:
        label = final[item_id(dataset, case)]
        expected = Label(case.expected.next_action, tuple(sorted(case.expected.evidence_turns)), "")
        if label.next_action == UNSURE:
            outcome, detail = "UNRESOLVED", f"  {label.comment}"
        elif label.answer == expected.answer:
            outcome, detail = "MATCH", ""
        else:
            outcome, detail = "DIFFERS", f"  final {label}, dataset expects {expected}"
        counts[outcome] += 1
        print_safe(f"{outcome:10} {case.id}{detail}")
    print_safe(f"{dict(counts)} dataset={dataset.name} v{dataset.version} split={dataset.split}")
    if kinds != {"human"}:
        print_safe("caution: not human ground truth, because at least one file is not human")
    return 0 if counts["MATCH"] == len(dataset.cases) else 1


def _write_new(path: Path, content: dict) -> None:
    """Write JSON to a new file; refusing to overwrite protects labels already filled in."""
    try:
        data = (json.dumps(content, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        with path.open("xb") as file:
            file.write(data)
    except (OSError, UnicodeEncodeError) as error:
        raise LabelError(f"cannot write {path}: {error}") from error


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Label a dataset and measure reviewer agreement.")
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name: str, run, help: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help)
        sub.add_argument("--dataset", required=True, type=Path)
        sub.set_defaults(run=run)
        return sub

    command("sheet", _sheet, "write a blank labelling sheet").add_argument("--out", required=True, type=Path)
    command("check", _check, "validate one label file").add_argument("labels", type=Path)
    compare = command("compare", _compare, "report agreement and list disagreements")
    compare.add_argument("labels", nargs=2, type=Path)
    compare.add_argument("--write-adjudication", type=Path, help="write the disagreements to this new file")
    resolve = command("resolve", _resolve, "compare final labels with what the dataset expects")
    resolve.add_argument("labels", nargs=2, type=Path)
    resolve.add_argument("--adjudication", type=Path, help="completed adjudication file")
    args = parser.parse_args(argv)

    try:
        dataset = load_dataset(args.dataset)
        if dataset.task != "interview_step":
            raise LabelError(f"labelling supports interview_step datasets only, not {dataset.task}")
        return args.run(args, dataset)
    except (DatasetError, LabelError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
