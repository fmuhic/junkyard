"""Extracts the track details from one message with the fine-tuned model and prints them as JSON.

Example:
    uv run extract.py "Kolsch - Grey (Tale Remix) [Kompakt] 124 BPM, key 8A"
"""

import json
import sys

from peft import PeftModel

from eval import generate_all, parse
from settings import load
from train import load_quantized_model, load_tokenizer


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit('Usage: uv run extract.py "<track announcement>"')

    model_config = load("model")
    tokenizer = load_tokenizer(model_config, padding_side="left")
    model = PeftModel.from_pretrained(load_quantized_model(model_config), load("paths")["adapter_dir"]).eval()
    prompt = [
        {"role": "system", "content": load("data")["system_prompt"]},
        {"role": "user", "content": sys.argv[1]},
    ]

    [answer] = generate_all(model, tokenizer, [prompt], **load("generation"))
    track = parse(answer)
    if track is None:
        raise SystemExit(f"The model did not answer with JSON:\n{answer}")
    print(json.dumps(track, indent=2))


if __name__ == "__main__":
    main()
