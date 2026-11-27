"""Fine-tunes the base model on the track-extraction data with QLoRA.

The base model is loaded in 4-bit and stays frozen. Only the small LoRA adapter is trained,
which is what lets this fit in the 4 GB of VRAM on the laptop GPU. The settings live in
config/model.toml, config/lora.toml and config/training.toml.
"""

import time
from datetime import timedelta

from datasets import load_dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainerCallback
from transformers.trainer_callback import PrinterCallback
from trl import SFTConfig, SFTTrainer

from settings import load


def format_duration(seconds: float) -> str:
    return str(timedelta(seconds=round(seconds)))


class ProgressPrinter(TrainerCallback):
    """Prints one line per training step with the loss, the time spent and the time left."""

    def on_train_begin(self, args, state, control, **kwargs):
        self.start = time.monotonic()
        print(f"\nTraining for {state.max_steps} steps ({args.num_train_epochs} epochs).\n", flush=True)

    def on_log(self, args, state, control, logs=None, **kwargs):
        logs = logs or {}
        if "eval_loss" in logs:
            print(f"  -> eval loss after epoch {state.epoch:.0f}: {logs['eval_loss']:.4f}", flush=True)
        if "loss" not in logs:
            return

        elapsed = time.monotonic() - self.start
        done = state.global_step / state.max_steps
        # The time left assumes the remaining steps take as long as the average step so far.
        left = elapsed / state.global_step * (state.max_steps - state.global_step)
        bar = "#" * round(done * 20) + "-" * (20 - round(done * 20))
        print(
            f"step {state.global_step:>3}/{state.max_steps} [{bar}] {done:4.0%}"
            f" | epoch {state.epoch:4.2f} | loss {logs['loss']:.4f}"
            f" | elapsed {format_duration(elapsed)} | left ~{format_duration(left)}",
            flush=True,
        )

    def on_train_end(self, args, state, control, **kwargs):
        print(f"\nTraining took {format_duration(time.monotonic() - self.start)}.", flush=True)


def load_tokenizer(model_config: dict, **kwargs):
    """Takes the contents of config/model.toml and passes kwargs on to from_pretrained."""
    model = model_config["model"]
    return AutoTokenizer.from_pretrained(model["name"], revision=model["revision"], **kwargs)


def load_quantized_model(model_config: dict):
    """Takes the contents of config/model.toml and loads the base model in 4-bit.

    Training, eval and extraction all load the model through this function.
    """
    model = model_config["model"]
    return AutoModelForCausalLM.from_pretrained(
        model["name"],
        revision=model["revision"],
        quantization_config=BitsAndBytesConfig(**model_config["quantization"]),
        dtype=model["dtype"],
        device_map={"": 0},
    )


def main() -> None:
    paths, model_config = load("paths"), load("model")

    tokenizer = load_tokenizer(model_config)
    model = load_quantized_model(model_config)
    lora = LoraConfig(**load("lora"))
    data = load_dataset("json", data_files={"train": paths["train_file"], "eval": paths["eval_file"]})

    config = SFTConfig(
        **load("training"),
        output_dir=paths["adapter_dir"],
        # The ProgressPrinter below needs a log entry after every step and replaces the progress bar.
        logging_steps=1,
        disable_tqdm=True,
    )

    trainer = SFTTrainer(
        model=model,
        args=config,
        train_dataset=data["train"],
        eval_dataset=data["eval"],
        processing_class=tokenizer,
        peft_config=lora,
        callbacks=[ProgressPrinter()],
    )
    # With the progress bar disabled, the trainer would also print every raw log dictionary.
    trainer.remove_callback(PrinterCallback)
    trainer.model.print_trainable_parameters()
    trainer.train()
    trainer.save_model(paths["adapter_dir"])
    print(f"Saved the LoRA adapter to {paths['adapter_dir']}")


if __name__ == "__main__":
    main()
