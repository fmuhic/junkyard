"""Generates the toy dataset: messy track announcements and the JSON we want extracted from them.

The base model can often find the facts but rarely answers in exactly the right format.
That makes the effect of fine-tuning easy to measure. The settings live in config/data.toml.
"""

import json
import random
from pathlib import Path

from settings import load

KEYS = [f"{number}{letter}" for number in range(1, 13) for letter in "AB"]


def make_name(rng: random.Random, generator: dict) -> str:
    def word() -> str:
        return "".join(rng.choice(generator["syllables"]) for _ in range(rng.randint(2, 3))).capitalize()

    return word() if rng.random() < generator["one_word_name_probability"] else f"{word()} {word()}"


def make_example(rng: random.Random, generator: dict, system_prompt: str) -> dict:
    """Takes the [generator] table of config/data.toml and returns one prompt-completion row."""
    remixer = make_name(rng, generator) if rng.random() < generator["remix_probability"] else None
    track = {
        "artist": make_name(rng, generator),
        "title": " ".join(rng.sample(generator["title_words"], rng.randint(1, 2))),
        "remixer": remixer,
        "label": f"{make_name(rng, generator)} {rng.choice(generator['label_suffixes'])}".strip(),
        "bpm": rng.randint(generator["bpm_min"], generator["bpm_max"]),
        "key": rng.choice(KEYS),
    }
    message = rng.choice(generator["templates"]).format(
        **track,
        remix_paren=f" ({remixer} Remix)" if remixer else "",
        remix_by=f", remixed by {remixer}" if remixer else "",
    )
    return {
        "prompt": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": message},
        ],
        "completion": [{"role": "assistant", "content": json.dumps(track)}],
    }


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(exist_ok=True)
    with path.open("w") as file:
        for row in rows:
            file.write(json.dumps(row) + "\n")


def main() -> None:
    data, paths = load("data"), load("paths")
    for split, path in [("train", paths["train_file"]), ("eval", paths["eval_file"])]:
        size, seed = data["splits"][split]["size"], data["splits"][split]["seed"]
        rng = random.Random(seed)
        rows = [make_example(rng, data["generator"], data["system_prompt"]) for _ in range(size)]
        write_jsonl(Path(path), rows)
        print(f"Wrote {path} ({size} rows)")


if __name__ == "__main__":
    main()
