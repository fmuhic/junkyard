"""Loads the language model, builds the prompts and generates answers in batches."""

import re
import time
from datetime import timedelta

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

from retrieval import Chunk

# The prompt asks the model to cite passages like this: "14 days [2]".
CITATION = re.compile(r"\[(\d+)\]")


def load_generator(model_config: dict):
    """Takes the contents of config/model.toml and returns the 4-bit model and its tokenizer."""
    model = model_config["model"]
    # Decoder-only models generate from the end of the input, so padding has to go on the left.
    tokenizer = AutoTokenizer.from_pretrained(model["name"], revision=model["revision"], padding_side="left")
    generator = AutoModelForCausalLM.from_pretrained(
        model["name"],
        revision=model["revision"],
        quantization_config=BitsAndBytesConfig(**model_config["quantization"]),
        dtype=model["dtype"],
        device_map={"": 0},
    )
    return generator.eval(), tokenizer


def rag_prompt(system_prompt: str, question: str, chunks: list[Chunk]) -> list[dict]:
    passages = "\n\n".join(f"[{number}] {chunk.content}" for number, chunk in enumerate(chunks, start=1))
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Passages:\n\n{passages}\n\nQuestion: {question}"},
    ]


def closed_book_prompt(system_prompt: str, question: str) -> list[dict]:
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Question: {question}"},
    ]


def generate_all(
    model,
    tokenizer,
    prompts: list[list[dict]],
    *,
    batch_size: int,
    max_new_tokens: int,
    progress_label: str | None = None,
) -> list[str]:
    """Answers the prompts in batches with greedy decoding, and returns the answers in prompt order.

    The prompts are batched shortest first. Every prompt in a batch is padded to the longest one,
    so mixing a short prompt with a long one wastes most of the short prompt's work.
    With a progress_label, it prints a line after each batch with the time spent and the time left.
    """
    texts = [tokenizer.apply_chat_template(p, add_generation_prompt=True, tokenize=False) for p in prompts]
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    answers: dict[int, str] = {}
    started = time.monotonic()
    for start in range(0, len(order), batch_size):
        batch = order[start : start + batch_size]
        inputs = tokenizer(
            [texts[i] for i in batch], return_tensors="pt", padding=True, add_special_tokens=False
        )
        with torch.no_grad():
            output = model.generate(**inputs.to(model.device), max_new_tokens=max_new_tokens, do_sample=False)
        decoded = tokenizer.batch_decode(output[:, inputs["input_ids"].shape[1] :], skip_special_tokens=True)
        answers.update(zip(batch, decoded, strict=True))
        if progress_label:
            elapsed = time.monotonic() - started
            left = elapsed / len(answers) * (len(prompts) - len(answers))
            print(
                f"  {progress_label}: {len(answers):>3}/{len(prompts)} answered"
                f" | elapsed {timedelta(seconds=round(elapsed))} | left ~{timedelta(seconds=round(left))}",
                flush=True,
            )
    # The model sometimes puts the citation on its own line, so each answer is joined into one line.
    return [" ".join(answers[i].split()) for i in range(len(prompts))]
