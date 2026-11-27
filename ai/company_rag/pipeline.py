"""The full question-answering pipeline, shared by the eval, ask.py and the freshness demo.

Retrieval reads only current documents and follows links between them. Before the model answers,
a grounding check refuses questions about things no passage mentions. When the model gives up,
it gets a second attempt with only the top passage.
"""

import re

import psycopg
from sentence_transformers import SentenceTransformer

from generation import CITATION, generate_all, rag_prompt
from retrieval import Chunk, Reranker, embed_questions, fetch_chunks, search

# Identifiers such as svc-ledger-08, SKU-3081-A and FIN-301, and capitalised names such as
# "Cape Town" or "Halvard Quarry".
CODE = re.compile(r"\b(?:svc-[a-z]+-\d+|SKU-\d{4}-[A-Z]|[A-Z]{2,4}-\d{3})\b")
NAME = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b")


def retrieve(
    conn: psycopg.Connection,
    embedder: SentenceTransformer,
    reranker: Reranker,
    question: str,
    retrieval: dict,
) -> list[Chunk]:
    """Returns the top passages for one question, without old documents and with links followed."""
    [embedding] = embed_questions(embedder, [question], retrieval["query_prefix"])
    ranked = search(conn, reranker, question, embedding, retrieval, current_only=True, follow_links=True)
    return fetch_chunks(conn, ranked[: retrieval["top_k"]])


def ungrounded_names(question: str, chunks: list[Chunk], allowlist: list[str]) -> list[str]:
    """Returns the names and codes in the question that none of the passages mention.

    A small model given passages about the Lisbon office will happily answer a question about the
    Oslo office with Lisbon's numbers. If "Oslo" appears in no passage, the passages can't be
    about Oslo, and the honest answer is NOT FOUND. The first word is skipped, because every
    question starts with a capital letter.
    """
    passages = " ".join(chunk.content for chunk in chunks)
    rest = question.split(maxsplit=1)[1] if " " in question else ""
    names = CODE.findall(question) + NAME.findall(rest)
    return [name for name in names if name not in allowlist and name not in passages]


def is_failed_answer(answer: str, refusal: str) -> bool:
    """Says whether an answer gave up, either with the refusal or with nothing but citations like "[1]".

    The second case happens when the answer has to start with "#", as channel names like
    "#oncall-billing" do. Chat models use "#" for headings, and a small model then drops the answer.
    """
    return refusal.lower() in answer.lower() or not CITATION.sub("", answer).strip(" .")


def answer_with_checks(
    model,
    tokenizer,
    questions: list[str],
    passages: list[list[Chunk]],
    generation: dict,
    progress_label: str | None = None,
) -> tuple[list[str], dict]:
    """Answers the questions with the grounding check and the second attempt.

    Returns the answers and two counts: how many questions the grounding check refused
    without calling the model, and how many failed answers the second attempt turned into answers.
    """
    refusal, allowlist = generation["refusal"], generation["grounding_allowlist"]
    settings = {"batch_size": generation["batch_size"], "max_new_tokens": generation["max_new_tokens"]}

    def ask(indexes: list[int], use_top_passage_only: bool, label: str | None) -> list[str]:
        prompts = [
            rag_prompt(
                generation["prompts"]["rag"],
                questions[i],
                passages[i][:1] if use_top_passage_only else passages[i],
            )
            for i in indexes
        ]
        return generate_all(model, tokenizer, prompts, **settings, progress_label=label)

    grounded = [
        i
        for i in range(len(questions))
        if not generation["grounding_check"] or not ungrounded_names(questions[i], passages[i], allowlist)
    ]
    answers = [refusal] * len(questions)
    for i, answer in zip(grounded, ask(grounded, False, progress_label), strict=True):
        answers[i] = answer

    # The second attempt sees only the top passage, so that passage alone must pass the grounding check.
    # Its citation [1] still points at the top passage, so citations stay correct.
    retried = 0
    if generation["retry_with_top_passage"]:
        retry = [
            i
            for i in grounded
            if is_failed_answer(answers[i], refusal)
            and passages[i]
            and not ungrounded_names(questions[i], passages[i][:1], allowlist)
        ]
        retry_label = f"{progress_label} retry" if progress_label else None
        for i, answer in zip(retry, ask(retry, True, retry_label), strict=True):
            if not is_failed_answer(answer, refusal):
                answers[i] = answer
                retried += 1

    return answers, {
        "refused by the grounding check": len(questions) - len(grounded),
        "answered on retry": retried,
    }
