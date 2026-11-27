"""Answers one question about Halvard Systems with the full pipeline and shows the sources it used.

Example:
    uv run ask.py "How many vacation days do employees in Lisbon get?"
"""

import sys

from db import connect
from generation import load_generator
from pipeline import answer_with_checks, retrieve, ungrounded_names
from quiet import quiet_model_loading
from retrieval import load_embedder, load_reranker
from settings import load


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit('Usage: uv run ask.py "<question>"')
    question = sys.argv[1]

    quiet_model_loading()
    retrieval, generation = load("retrieval"), load("generation")
    embedder, reranker = load_embedder(retrieval), load_reranker(retrieval)
    model, tokenizer = load_generator(load("model"))
    with connect() as conn:
        chunks = retrieve(conn, embedder, reranker, question, retrieval)
    [reply], _ = answer_with_checks(model, tokenizer, [question], [chunks], generation)

    missing = ungrounded_names(question, chunks, generation["grounding_allowlist"])
    if generation["grounding_check"] and missing:
        reply += f" (no passage mentions {', '.join(missing)})"
    print(f"\n{reply}\n\nPassages:")
    for number, chunk in enumerate(chunks, start=1):
        print(f"  [{number}] {chunk.document_id} (chunk {chunk.id})")


if __name__ == "__main__":
    main()
