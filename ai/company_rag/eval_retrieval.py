"""Measures how well each search strategy finds the right chunks, without involving the language model.

A question counts as found at k when every one of its evidence sentences is in the top k chunks.
Unanswerable questions have no evidence, so they are left out here.
"""

import json
import time
from pathlib import Path

from db import connect
from quiet import quiet_model_loading
from retrieval import (
    embed_questions,
    fetch_chunks,
    gold_chunks,
    hybrid_search,
    keyword_search,
    load_embedder,
    load_reranker,
    rerank,
    score_candidates,
    search,
    vector_search,
)
from settings import load

# The last two add the improvements one at a time, so each one's effect can be seen on its own.
STRATEGIES = ["keyword", "vector", "hybrid", "hybrid + rerank", "+ filters", "+ filters + links"]


def found_at(ranking: list[int], gold: list[set[int]], k: int) -> bool:
    top = set(ranking[:k])
    return all(top & chunks for chunks in gold)


def reciprocal_rank(ranking: list[int], gold: list[set[int]]) -> float:
    """Returns 1 / rank of the first chunk that contains any evidence sentence, or 0 if none does."""
    relevant = set().union(*gold)
    return next((1 / rank for rank, chunk in enumerate(ranking, start=1) if chunk in relevant), 0.0)


def main() -> None:
    quiet_model_loading()
    paths, retrieval = load("paths"), load("retrieval")
    questions = [json.loads(line) for line in Path(paths["questions_file"]).read_text().splitlines()]
    questions = [q for q in questions if q["type"] != "unanswerable"]
    depth = max(retrieval["recall_at"])

    started = time.monotonic()
    embedder, reranker = load_embedder(retrieval), load_reranker(retrieval)
    texts = [q["question"] for q in questions]
    embeddings = embed_questions(embedder, texts, retrieval["query_prefix"])
    rankings = {strategy: [] for strategy in STRATEGIES}
    golds = []
    with connect() as conn:
        for question, text, embedding in zip(questions, texts, embeddings, strict=True):
            score_candidates(conn, reranker, text, embedding, retrieval)
            hybrid = hybrid_search(conn, text, embedding, retrieval["candidates"], retrieval["rrf_k"])
            filtered = search(
                conn, reranker, text, embedding, retrieval, current_only=True, follow_links=True
            )
            rankings["keyword"].append(keyword_search(conn, text, depth))
            rankings["vector"].append(vector_search(conn, embedding, depth))
            rankings["hybrid"].append(hybrid[:depth])
            rankings["hybrid + rerank"].append(rerank(reranker, text, fetch_chunks(conn, hybrid))[:depth])
            rankings["+ filters"].append(
                search(conn, reranker, text, embedding, retrieval, current_only=True)[:depth]
            )
            rankings["+ filters + links"].append(filtered[:depth])
            golds.append(gold_chunks(conn, question))
    elapsed = time.monotonic() - started

    results = {}
    for strategy, ranks in rankings.items():
        pairs = list(zip(ranks, golds, strict=True))
        results[strategy] = {
            f"recall@{k}": sum(found_at(r, g, k) for r, g in pairs) / len(pairs)
            for k in retrieval["recall_at"]
        }
        results[strategy]["MRR"] = sum(reciprocal_rank(r, g) for r, g in pairs) / len(pairs)

    types = sorted({q["type"] for q in questions})
    k = retrieval["top_k"]
    by_type = {
        strategy: {
            kind: sum(
                found_at(r, g, k)
                for r, g, q in zip(rankings[strategy], golds, questions, strict=True)
                if q["type"] == kind
            )
            / sum(q["type"] == kind for q in questions)
            for kind in types
        }
        for strategy in STRATEGIES
    }

    print(f"\nRetrieval on {len(questions)} answerable questions ({elapsed:.1f}s, including model loading)\n")
    columns = list(results["keyword"])
    print(f"{'strategy':18}" + "".join(f"{c:>11}" for c in columns))
    for strategy, row in results.items():
        print(
            f"{strategy:18}"
            + "".join(f"{row[c]:>11.0%}" if c != "MRR" else f"{row[c]:>11.2f}" for c in columns)
        )

    print(f"\nrecall@{k} by question type\n")
    print(f"{'strategy':18}" + "".join(f"{t:>14}" for t in types))
    for strategy in STRATEGIES:
        print(f"{strategy:18}" + "".join(f"{by_type[strategy][t]:>14.0%}" for t in types))

    out = Path(paths["outputs_dir"]) / "retrieval.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"overall": results, f"recall@{k}_by_type": by_type}, indent=2) + "\n")
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
