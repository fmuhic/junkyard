"""Runs the held-out eval set through the base model and the fine-tuned model and compares them.

Both runs use the same loaded model. The adapter is switched off for the base run, so the only
difference between the two results is the LoRA adapter.
"""

import json
import re
import time
from pathlib import Path

import torch
from peft import PeftModel

from settings import load
from train import load_quantized_model, load_tokenizer

FIELDS = ["artist", "title", "remixer", "label", "bpm", "key"]


def generate_all(
    model,
    tokenizer,
    prompts: list[list[dict]],
    *,
    batch_size: int,
    max_new_tokens: int,
    progress_label: str | None = None,
) -> list[str]:
    """Answers the prompts in batches. With a progress_label, it prints a line before each batch."""
    answers = []
    started = time.monotonic()
    for start in range(0, len(prompts), batch_size):
        if progress_label:
            elapsed = time.monotonic() - started
            print(f"{progress_label}: answered {start}/{len(prompts)} messages ({elapsed:.0f}s)", flush=True)
        texts = [
            tokenizer.apply_chat_template(p, add_generation_prompt=True, tokenize=False)
            for p in prompts[start : start + batch_size]
        ]
        inputs = tokenizer(texts, return_tensors="pt", padding=True, add_special_tokens=False)
        with torch.no_grad():
            output = model.generate(**inputs.to(model.device), max_new_tokens=max_new_tokens, do_sample=False)
        new_tokens = output[:, inputs["input_ids"].shape[1] :]
        answers += tokenizer.batch_decode(new_tokens, skip_special_tokens=True)
    if progress_label:
        print(
            f"{progress_label}: answered all {len(prompts)} messages in {time.monotonic() - started:.0f}s",
            flush=True,
        )
    return answers


def parse(answer: str) -> dict | None:
    """Finds the JSON object in an answer, even if the model wrapped it in other text."""
    match = re.search(r"\{.*\}", answer, re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group())
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def score(answers: list[str], expected: list[dict]) -> dict:
    parsed = [parse(a) for a in answers]
    field_hits = sum(
        p is not None and str(p.get(f)) == str(e[f])
        for p, e in zip(parsed, expected, strict=True)
        for f in FIELDS
    )
    return {
        "answer is only JSON": sum(a.strip().startswith("{") and a.strip().endswith("}") for a in answers),
        "JSON can be parsed": sum(p is not None for p in parsed),
        "all fields correct": sum(
            p is not None and all(str(p.get(f)) == str(e[f]) for f in FIELDS)
            for p, e in zip(parsed, expected, strict=True)
        ),
        "field accuracy": field_hits / (len(expected) * len(FIELDS)),
    }


def field_accuracy(answers: list[str], expected: list[dict], field: str) -> float:
    parsed = [parse(a) for a in answers]
    hits = sum(
        p is not None and str(p.get(field)) == str(e[field]) for p, e in zip(parsed, expected, strict=True)
    )
    return hits / len(expected)


def main() -> None:
    paths, model_config = load("paths"), load("model")
    generation, examples_to_show = load("generation"), load("eval")["examples_to_show"]

    rows = [json.loads(line) for line in Path(paths["eval_file"]).read_text().splitlines()]
    prompts = [row["prompt"] for row in rows]
    expected = [json.loads(row["completion"][0]["content"]) for row in rows]

    # Decoder-only models generate from the end of the input, so padding has to go on the left.
    tokenizer = load_tokenizer(model_config, padding_side="left")
    model = PeftModel.from_pretrained(load_quantized_model(model_config), paths["adapter_dir"]).eval()

    with model.disable_adapter():
        base_answers = generate_all(model, tokenizer, prompts, **generation, progress_label="Base model")
    tuned_answers = generate_all(model, tokenizer, prompts, **generation, progress_label="Fine-tuned model")

    base_score, tuned_score = score(base_answers, expected), score(tuned_answers, expected)
    print(f"\n{'':24}{'base':>10}{'fine-tuned':>12}   (out of {len(rows)})")
    for name in base_score:
        base, tuned = base_score[name], tuned_score[name]
        if isinstance(base, float):
            print(f"{name:24}{base:>10.0%}{tuned:>12.0%}")
        else:
            print(f"{name:24}{base:>10}{tuned:>12}")

    print(f"\n{'field accuracy':24}{'base':>10}{'fine-tuned':>12}")
    for field in FIELDS:
        print(
            f"  {field:22}{field_accuracy(base_answers, expected, field):>10.0%}"
            f"{field_accuracy(tuned_answers, expected, field):>12.0%}"
        )

    print("\nA few examples:")
    examples = zip(rows, base_answers, tuned_answers, strict=True)
    for row, base, tuned in list(examples)[:examples_to_show]:
        print(f"\nMESSAGE:    {row['prompt'][1]['content']}")
        print(f"BASE:       {base.strip()}")
        print(f"FINE-TUNED: {tuned.strip()}")


if __name__ == "__main__":
    main()
