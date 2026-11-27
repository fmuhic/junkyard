"""Grades answers against the expected values and summarizes the results."""

import re

from generation import CITATION


def contains_answer(answer: str, expected: str) -> bool:
    """Checks whether the answer states the expected value.

    Numbers are compared as numbers, so "14 characters" matches "14" but "140" doesn't.
    Names and codes must appear as whole words, so "Go" doesn't match inside "ago".
    Citation markers like [2] are removed first, so they aren't mistaken for numbers.
    """
    text = CITATION.sub(" ", answer)
    if re.fullmatch(r"\d+(\.\d+)?", expected):
        numbers = re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))
        return any(float(number) == float(expected) for number in numbers)
    return re.search(rf"(?<![\w#-]){re.escape(expected)}(?![\w-])", text, re.IGNORECASE) is not None


def grade(question: dict, answer: str, refusal: str) -> dict:
    """Sorts an answer into correct, refused or hallucinated.

    For an unanswerable question, refusing is the correct answer and anything else is a
    hallucination. For an answerable question, a wrong answer is a hallucination and a refusal
    is neither right nor made up. An outdated answer gives the value from the replaced policy.
    """
    refused = refusal.lower() in answer.lower()
    if question["answer"] is None:
        return {"correct": refused, "refused": refused, "hallucinated": not refused, "outdated": False}
    correct = not refused and contains_answer(answer, question["answer"])
    outdated = (
        question["outdated_answer"] is not None
        and not correct
        and contains_answer(answer, question["outdated_answer"])
    )
    return {
        "correct": correct,
        "refused": refused,
        "hallucinated": not refused and not correct,
        "outdated": outdated,
    }


def cites_evidence(answer: str, passage_ids: list[int], gold: list[set[int]]) -> bool:
    """Checks whether any passage number the answer cites points at a chunk with the evidence."""
    relevant = set().union(*gold) if gold else set()
    cited = [int(n) for n in CITATION.findall(answer) if 1 <= int(n) <= len(passage_ids)]
    return any(passage_ids[n - 1] in relevant for n in cited)


def summarize(questions: list[dict], grades: list[dict], citations: list[bool] | None) -> dict:
    """Returns the headline metrics. Citation accuracy only exists for systems that get passages."""
    answerable = [g for q, g in zip(questions, grades, strict=True) if q["answer"] is not None]
    unanswerable = [g for q, g in zip(questions, grades, strict=True) if q["answer"] is None]
    updated = [g for q, g in zip(questions, grades, strict=True) if q["type"] == "updated"]
    summary = {
        "overall accuracy": sum(g["correct"] for g in grades) / len(grades),
        "answerable accuracy": sum(g["correct"] for g in answerable) / len(answerable),
        "hallucination rate": sum(g["hallucinated"] for g in grades) / len(grades),
        "correct refusals": sum(g["refused"] for g in unanswerable) / len(unanswerable),
        "needless refusals": sum(g["refused"] for g in answerable) / len(answerable),
        "outdated answers": sum(g["outdated"] for g in updated),
    }
    if citations is not None:
        cited = [
            c for q, g, c in zip(questions, grades, citations, strict=True) if q["answer"] and g["correct"]
        ]
        summary["citation accuracy"] = sum(cited) / max(len(cited), 1)
    return summary


def accuracy_by_type(questions: list[dict], grades: list[dict]) -> dict[str, float]:
    types = list(dict.fromkeys(q["type"] for q in questions))
    return {
        kind: sum(g["correct"] for q, g in zip(questions, grades, strict=True) if q["type"] == kind)
        / sum(q["type"] == kind for q in questions)
        for kind in types
    }
