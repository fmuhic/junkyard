"""Answers every question with each system and compares them.

closed book     the model alone, with no documents
baseline RAG    hybrid search and reranking over all chunks, the top 4 passages
full pipeline   the system this study proposes (see pipeline.py)
oracle          the chunks that contain the evidence, handed over directly

The oracle is the ceiling. The gap between the full pipeline and the oracle is lost to retrieval,
and the gap between the oracle and 100% is lost to the model reading the passages.
"""

import argparse
import gc
import json
import time
from datetime import timedelta
from pathlib import Path

import torch

from db import connect
from generation import closed_book_prompt, generate_all, load_generator, rag_prompt
from grading import accuracy_by_type, cites_evidence, grade, summarize
from pipeline import answer_with_checks
from quiet import quiet_model_loading
from retrieval import (
    embed_questions,
    fetch_chunks,
    gold_chunks,
    load_embedder,
    load_reranker,
    score_candidates,
    search,
)
from settings import load

SYSTEMS = {
    "closed_book": "closed book",
    "baseline_rag": "baseline RAG",
    "full_pipeline": "full pipeline",
    "oracle": "oracle",
}


def retrieve_passages(questions: list[dict], retrieval: dict) -> tuple[dict, list, dict]:
    """Retrieves passages for every system before the language model is loaded.

    Returns the passage ids per system, the evidence chunks per question and every chunk used.
    """
    embedder, reranker = load_embedder(retrieval), load_reranker(retrieval)
    texts = [q["question"] for q in questions]
    embeddings = embed_questions(embedder, texts, retrieval["query_prefix"])
    top_k = retrieval["top_k"]
    passages = {"baseline_rag": [], "full_pipeline": [], "oracle": []}
    golds = []
    with connect() as conn:
        for question, text, embedding in zip(questions, texts, embeddings, strict=True):
            score_candidates(conn, reranker, text, embedding, retrieval)
            baseline = search(conn, reranker, text, embedding, retrieval)[:top_k]
            full = search(conn, reranker, text, embedding, retrieval, current_only=True, follow_links=True)
            gold = gold_chunks(conn, question)
            passages["baseline_rag"].append(baseline)
            passages["full_pipeline"].append(full[:top_k])
            # An unanswerable question has no evidence, so the oracle gets the baseline's passages.
            # Refusing them is the right answer.
            passages["oracle"].append(sorted(set().union(*gold)) if gold else baseline)
            golds.append(gold)
        used = sorted({i for lists in passages.values() for ids in lists for i in ids})
        chunks = {chunk.id: chunk for chunk in fetch_chunks(conn, used)}

    # The embedder and reranker leave the GPU before the language model needs it.
    del embedder, reranker
    gc.collect()
    torch.cuda.empty_cache()
    return passages, golds, chunks


def answer(system: str, model, tokenizer, questions, passages, chunks, generation, label) -> list[str]:
    """Answers every question with one system."""
    texts = [q["question"] for q in questions]
    settings = {"batch_size": generation["batch_size"], "max_new_tokens": generation["max_new_tokens"]}
    if system == "closed_book":
        prompts = [closed_book_prompt(generation["prompts"]["closed_book"], text) for text in texts]
        return generate_all(model, tokenizer, prompts, **settings, progress_label=label)

    passage_chunks = [[chunks[i] for i in ids] for ids in passages[system]]
    if system == "full_pipeline":
        answers, counts = answer_with_checks(model, tokenizer, texts, passage_chunks, generation, label)
        for what, count in counts.items():
            print(f"  {label}: {count} questions {what}", flush=True)
        return answers

    prompts = [
        rag_prompt(generation["prompts"]["rag"], t, c) for t, c in zip(texts, passage_chunks, strict=True)
    ]
    return generate_all(model, tokenizer, prompts, **settings, progress_label=label)


def main() -> None:
    parser = argparse.ArgumentParser(description="Answers every question with each system and compares them.")
    parser.add_argument("--systems", nargs="+", choices=list(SYSTEMS), help="overrides config/eval.toml")
    chosen = parser.parse_args().systems

    quiet_model_loading()
    started = time.monotonic()
    paths, retrieval, generation, evaluation = (
        load("paths"),
        load("retrieval"),
        load("generation"),
        load("eval"),
    )
    systems = chosen or evaluation["systems"]
    questions = [json.loads(line) for line in Path(paths["questions_file"]).read_text().splitlines()]
    out_dir = Path(paths["outputs_dir"])
    out_dir.mkdir(exist_ok=True)

    print(f"Retrieving passages for {len(questions)} questions...", flush=True)
    passages, golds, chunks = retrieve_passages(questions, retrieval)
    print(f"Loading the language model... ({time.monotonic() - started:.0f}s so far)", flush=True)
    model, tokenizer = load_generator(load("model"))
    print(f"Answering with {len(systems)} systems. ({time.monotonic() - started:.0f}s so far)\n", flush=True)

    summaries, by_type, answers_by_system = {}, {}, {}
    for number, system in enumerate(systems, start=1):
        label = f"[{number}/{len(systems)}] {SYSTEMS[system]}"
        answers = answer(system, model, tokenizer, questions, passages, chunks, generation, label)
        grades = [grade(q, a, generation["refusal"]) for q, a in zip(questions, answers, strict=True)]
        citations = None
        if system != "closed_book":
            citations = [
                cites_evidence(a, ids, gold)
                for a, ids, gold in zip(answers, passages[system], golds, strict=True)
            ]
        summaries[system] = summarize(questions, grades, citations)
        by_type[system] = accuracy_by_type(questions, grades)
        answers_by_system[system] = answers
        write_answers(out_dir / f"answers-{system}.jsonl", questions, answers, grades, passages.get(system))

    print_results(systems, summaries, by_type)
    print_examples(questions, answers_by_system, evaluation["examples_to_show"], generation["refusal"])

    elapsed = time.monotonic() - started
    results = {"summary": summaries, "accuracy_by_type": by_type, "seconds": round(elapsed)}
    (out_dir / "answers.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"\nSaved {out_dir / 'answers.json'} and one answers-<system>.jsonl file per system.")
    print(f"The whole eval took {timedelta(seconds=round(elapsed))}.")


def write_answers(path: Path, questions, answers, grades, passages) -> None:
    with path.open("w") as file:
        for index, (q, a, g) in enumerate(zip(questions, answers, grades, strict=True)):
            row = {
                "id": q["id"],
                "type": q["type"],
                "question": q["question"],
                "expected": q["answer"],
                "answer": a,
            }
            row |= g | {"passages": passages[index] if passages else []}
            file.write(json.dumps(row) + "\n")


def print_results(systems: list[str], summaries: dict, by_type: dict) -> None:
    header = f"{'':22}" + "".join(f"{SYSTEMS[s]:>15}" for s in systems)
    print("\n" + header)
    for metric in summaries[systems[-1]]:
        cells = []
        for system in systems:
            value = summaries[system].get(metric)
            cells.append("-" if value is None else str(value) if isinstance(value, int) else f"{value:.0%}")
        print(f"{metric:22}" + "".join(f"{c:>15}" for c in cells))

    print("\naccuracy by question type\n")
    print(header)
    for kind in by_type[systems[-1]]:
        print(f"{kind:22}" + "".join(f"{by_type[s][kind]:>15.0%}" for s in systems))


def print_examples(questions: list[dict], answers_by_system: dict, count: int, refusal: str) -> None:
    """Prints how every system answered one question of each of the first few question types."""
    print("\nA few examples:")
    for kind in list(dict.fromkeys(q["type"] for q in questions))[:count]:
        index = next(i for i, q in enumerate(questions) if q["type"] == kind)
        print(f"\nQUESTION ({kind}): {questions[index]['question']}")
        print(f"  {'expected':15}{questions[index]['answer'] or refusal}")
        for system, answers in answers_by_system.items():
            print(f"  {SYSTEMS[system]:15}{answers[index]}")


if __name__ == "__main__":
    main()
