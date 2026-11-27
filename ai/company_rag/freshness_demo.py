"""Shows that RAG picks up a changed fact as soon as the one changed document is re-indexed.

It asks a question, raises the fact in the database, asks again, and then restores the original.
Changing the same fact inside a model's weights would mean new training data and a training run.
The settings live in config/freshness.toml.
"""

import json
import time
from pathlib import Path

from db import connect
from generation import load_generator
from indexing import index_documents
from make_corpus import load_policies, policy_templates
from pipeline import answer_with_checks, retrieve
from quiet import quiet_model_loading
from retrieval import load_embedder, load_reranker
from settings import load


def main() -> None:
    quiet_model_loading()
    paths, retrieval, generation = load("paths"), load("retrieval"), load("generation")
    chunking, freshness = load("chunking"), load("freshness")

    documents = [json.loads(line) for line in Path(paths["documents_file"]).read_text().splitlines()]
    original = next(d for d in documents if d["id"] == freshness["document_id"])
    template = policy_templates(load_policies(load("policies")))[freshness["fact"]]
    facts = json.loads(Path(paths["facts_file"]).read_text())
    policy = next(p for p in facts["policies"] if p["code"] == original["code"])
    old_value = next(v for v in policy["versions"] if v["version"] == original["version"])["facts"][
        freshness["fact"]
    ]
    new_value = old_value + freshness["increase_by"]
    # Every value any version of this fact has had, so a passage from an old version is labelled too.
    known_values = [v["facts"][freshness["fact"]] for v in policy["versions"]] + [new_value]
    old_sentence, new_sentence = template.sentence.format(v=old_value), template.sentence.format(v=new_value)
    changed = {**original, "body": original["body"].replace(old_sentence, new_sentence)}

    embedder, reranker = load_embedder(retrieval), load_reranker(retrieval)
    model, tokenizer = load_generator(load("model"))
    question = freshness["question"]

    with connect() as conn:

        def ask() -> str:
            """Answers the question and says which retrieved passage states which value.

            That separates the two halves of RAG. The passages show whether the knowledge changed,
            and the answer shows whether the model read it.
            """
            chunks = retrieve(conn, embedder, reranker, question, retrieval)
            [reply], _ = answer_with_checks(model, tokenizer, [question], [chunks], generation)
            lines = [f"   answer:  {reply}"]
            for number, chunk in enumerate(chunks, start=1):
                states = [f"{v} EUR" for v in known_values if template.sentence.format(v=v) in chunk.content]
                lines.append(
                    f"   [{number}] {chunk.document_id:12} {'states ' + states[0] if states else ''}"
                )
            return "\n".join(lines)

        print(f"\nQUESTION: {question}\n")
        print(f"1. Before the change ({original['id']} says {old_value} EUR):\n{ask()}\n")
        try:
            started = time.monotonic()
            count = index_documents(conn, embedder, [changed], **chunking)
            elapsed = time.monotonic() - started
            print(
                f"2. Changed the document to {new_value} EUR and re-indexed its {count} chunks "
                f"in {elapsed:.2f}s.\n"
            )
            print(f"3. After the change:\n{ask()}\n")
        finally:
            index_documents(conn, embedder, [original], **chunking)
            print(f"4. Restored the original document ({old_value} EUR).")


if __name__ == "__main__":
    main()
