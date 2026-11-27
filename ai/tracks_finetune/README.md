# Teaching a 0.5B Model to Read Track Announcements with QLoRA

*A small, reproducible fine-tuning study that runs on a 4 GB laptop GPU.*

![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![PyTorch](https://img.shields.io/badge/PyTorch-2.15-EE4C2C?logo=pytorch&logoColor=white)
![Model](https://img.shields.io/badge/base%20model-Qwen2.5--0.5B--Instruct-7B3FE4)
![Method](https://img.shields.io/badge/method-QLoRA-2EA44F)
![GPU](https://img.shields.io/badge/GPU-RTX%20A500%204%20GB-76B900?logo=nvidia&logoColor=white)
![uv](https://img.shields.io/badge/managed%20with-uv-DE5FE9)

> **Abstract.** We fine-tune Qwen2.5-0.5B-Instruct with QLoRA to turn messy, free-text track
> announcements into a fixed JSON record. The adapter has 8.8M trainable parameters, which is 1.75%
> of the model. It trains in **1 minute 42 seconds** on a 4 GB laptop GPU, from 400 synthetic examples.
> On 60 held-out messages, the share of fully correct records rises from **6 of 60 to 59 of 60**,
> and field accuracy rises from **54% to 100%**. The base model already understood the task. What it
> lacked were the conventions: bare JSON, Camelot keys, and splitting "Artist's Title" correctly.
> That is exactly the kind of gap LoRA closes cheaply.

---

## Quick start

```sh
uv sync                                        # create .venv from uv.lock
uv run check_gpu.py                            # confirm PyTorch can use the GPU
uv run make_data.py                            # write data/train.jsonl and data/eval.jsonl
HF_HUB_OFFLINE=1 uv run train.py               # train the adapter (~2 min)
HF_HUB_OFFLINE=1 uv run eval.py                # compare the base and fine-tuned models
HF_HUB_OFFLINE=1 uv run extract.py "<message>" # extract one record
```

> [!TIP]
> Run the first `train.py` **without** `HF_HUB_OFFLINE=1`, so the base model (about 1 GB) can download.
> After that, keep the flag on. With it, the model loads in about 3 seconds. Without it, loading
> waited about two minutes on Hugging Face Hub checks on our machine.

### Configuration

Every setting lives in a TOML file under [`config/`](config/). Each script reads the files it needs
in `main()` through `settings.load()` and passes the values on as arguments, so importing a module
never reads config.

| File | Contents |
|---|---|
| `paths.toml` | dataset files and the adapter output folder |
| `model.toml` | base model, revision and 4-bit quantization |
| `lora.toml` | LoRA rank, alpha, dropout and target modules |
| `training.toml` | SFT hyperparameters, passed straight to TRL's `SFTConfig` |
| `data.toml` | system prompt, split sizes and seeds, templates and vocabulary |
| `generation.toml` | batch size and answer length, used by `eval.py` and `extract.py` |
| `eval.toml` | the number of examples `eval.py` prints |

---

## 1. Background

### 1.1 Fine-tuning vs. prompting vs. RAG

| Approach | Changes | Best for |
|---|---|---|
| Prompting | the input | quick wins and a baseline |
| RAG | what the model can *see* | facts, private or changing knowledge, citations |
| **Fine-tuning** | **how the model *behaves*** | **format, style, conventions, narrow skills** |

Fine-tuning teaches behaviour. It is a poor way to teach facts, which is RAG's job.

### 1.2 LoRA

Full fine-tuning updates every weight matrix $W \in \mathbb{R}^{d \times k}$. LoRA freezes $W$ and
learns a low-rank update in its place:

$$
W' = W + \frac{\alpha}{r} BA, \qquad B \in \mathbb{R}^{d \times r},\; A \in \mathbb{R}^{r \times k},\; r \ll \min(d, k)
$$

Only $A$ and $B$ are trained. With $r = 16$ on every linear layer of a 0.5B model, that comes to
**8,798,208 parameters (1.75%)**. The adapter file is about 18 MB.

### 1.3 QLoRA

QLoRA stores the frozen base weights in **4-bit NF4** and computes in bf16. Gradients flow through
the quantized weights into the LoRA matrices only. This is what makes training fit in 4 GB of VRAM.

---

## 2. Task and goals

**Input** is a free-text announcement in any of 8 styles:

```text
Been playing Andru Selselno's Frequency all week. 123 BPM in 3A, out now on Kamir Music
```

**Output** is a single JSON object and nothing else:

```json
{"artist": "Andru Selselno", "title": "Frequency", "remixer": null, "label": "Kamir Music", "bpm": 123, "key": "3A"}
```

| Field | Type | Rule |
|---|---|---|
| `artist` | string | the main artist, without the possessive `'s` |
| `title` | string | the track title, without the remix suffix |
| `remixer` | string \| `null` | `null` when the track is not a remix |
| `label` | string | copied exactly |
| `bpm` | integer | the tempo |
| `key` | string | the Camelot code (`1A`–`12B`), not a musical key like `C` |

### Goals

| # | Goal | Target |
|---|---|---|
| **G1** | **Format.** The answer is bare JSON that parses. | 100% |
| **G2** | **Conventions.** Artist split, Camelot key and `null` remixer are correct. | ≥ 95% field accuracy |
| **G3** | **Budget.** Training fits in 4 GB of VRAM and takes minutes, not hours. | < 5 min |
| **G4** | **Evidence.** A measured comparison with the base model on held-out data. | same prompts, same decoding |

---

## 3. Method

```mermaid
flowchart LR
    A[make_data.py<br/>8 templates<br/>random names]:::data --> B[(train.jsonl<br/>400 rows)]:::data
    A --> C[(eval.jsonl<br/>60 rows)]:::data
    B --> D[train.py<br/>QLoRA SFT]:::train
    Q[Qwen2.5-0.5B<br/>frozen, 4-bit]:::model --> D
    D --> E[LoRA adapter<br/>18 MB]:::train
    C --> F[eval.py<br/>adapter off vs. on]:::eval
    E --> F
    Q --> F
    F --> G[metrics<br/>+ examples]:::eval
    classDef data fill:#1f6feb,stroke:#1f6feb,color:#fff
    classDef model fill:#8250df,stroke:#8250df,color:#fff
    classDef train fill:#2da44e,stroke:#2da44e,color:#fff
    classDef eval fill:#bf8700,stroke:#bf8700,color:#fff
```

### 3.1 Data

`make_data.py` builds every example from random syllables (`"Lodru Umsel"`, `"Fenostvex Anka Records"`),
a fixed list of title words, a BPM between 118 and 140, and a random Camelot key. Half of the tracks
are remixes. The train and eval splits use different random seeds, so no eval message appears in
training.

> [!NOTE]
> **All data is synthetic dummy data.** Every artist, remixer and label name is made of
> generated syllables, and any resemblance to a real name is coincidence. We checked all 460 rows
> against the generator's vocabulary.

The examples use TRL's *prompt–completion* format. The loss is computed **only on the completion**,
so the model learns to write answers and not prompts.

### 3.2 Training configuration

These values come from `config/model.toml`, `config/lora.toml` and `config/training.toml`.

| Setting | Value | | Setting | Value |
|---|---|---|---|---|
| Base model | Qwen2.5-0.5B-Instruct | | LoRA rank $r$ / $\alpha$ | 16 / 32 |
| Quantization | 4-bit NF4, double quant | | Target modules | all linear layers |
| Compute dtype | bf16 | | LoRA dropout | 0.05 |
| Epochs | 2 (50 steps) | | Learning rate | 2e-4, cosine, 5% warmup |
| Effective batch | 16 (4 × 4 accumulation) | | Max length | 512 tokens |
| Activation checkpointing | on | | Hardware | RTX A500 Laptop, 4 GB |

### 3.3 Evaluation

`eval.py` loads the model **once** and answers the eval set twice: first with the adapter
**disabled** (the base model), then with it **enabled**. Both runs use the same prompts and greedy
decoding, so the adapter is the only thing that differs.

| Metric | Definition |
|---|---|
| answer is only JSON | the reply starts with `{` and ends with `}` |
| JSON can be parsed | a JSON object can be found anywhere in the reply |
| all fields correct | all six fields match the expected record exactly |
| field accuracy | the share of individual fields that match |

---

## 4. Results

### 4.1 Main comparison (n = 60)

| Metric | Base | Fine-tuned | Δ | Goal |
|---|:---:|:---:|:---:|:---:|
| answer is only JSON | 41 (68%) | **60 (100%)** | +32 pts | ✅ G1 |
| JSON can be parsed | 58 (97%) | **60 (100%)** | +3 pts | ✅ G1 |
| all fields correct | 6 (10%) | **59 (98%)** | **+88 pts** | ✅ G2 |
| field accuracy | 54% | **100%** (359/360) | +46 pts | ✅ G2 |
| training time | — | **1 min 42 s** | | ✅ G3 |

### 4.2 Per-field accuracy

| Field | Base | | Fine-tuned | |
|---|---:|---|---:|---|
| `artist` | 27% | `███░░░░░░░` | **100%** | `██████████` |
| `key` | 30% | `███░░░░░░░` | **100%** | `██████████` |
| `title` | 52% | `█████░░░░░` | **100%** | `██████████` |
| `remixer` | 67% | `███████░░░` | **100%** | `██████████` |
| `label` | 68% | `███████░░░` | **98%** | `██████████` |
| `bpm` | 82% | `████████░░` | **100%** | `██████████` |

The base model's weakest fields are exactly the **conventions**. It returns `null` or merges the
artist into the title for "Artist's Title", and it answers `"C"` for a Camelot key. Fields that
only need copying, like `bpm`, were already mostly right.

### 4.3 Training dynamics

| Step | 1 | 5 | 10 | 25 (epoch 1) | 50 (epoch 2) |
|---|---|---|---|---|---|
| train loss | 0.2732 | 0.0548 | 0.0068 | 0.0159 | 0.0007 |
| eval loss | | | | **0.0019** | **0.0020** |

The model learns the task within the first ~10 steps. The eval loss doesn't improve in epoch 2, so
**one epoch is enough** for this task.

### 4.4 Qualitative examples

```diff
  MESSAGE: Been playing Andru Selselno's Frequency all week. 123 BPM in 3A, out now on Kamir Music
- BASE:       ```json { "artist": null, "title": "Andru Selselno's Frequency", ..., "key": "C" } ```
+ FINE-TUNED: {"artist": "Andru Selselno", "title": "Frequency", "remixer": null, "label": "Kamir Music", "bpm": 123, "key": "3A"}

  MESSAGE: Promo: Lolo Ummirfen – Neon Orbit. Release via Selra Ostfenum Trax. (129 BPM, 9B)
- BASE:       { "artist": null, "title": "Neon Orbit", "label": "Selra Ostfenuk Trax", "key": null, ... }
+ FINE-TUNED: {"artist": "Lolo Ummirfen", "title": "Neon Orbit", "remixer": null, "label": "Selra Ostfenum Trax", "bpm": 129, "key": "9B"}
```

The adapter also handled a message whose style **appears in none of the 8 training templates**:

```console
$ HF_HUB_OFFLINE=1 uv run extract.py "OUT NOW: Velra Kost - Night Bus (Mira Lund Remix) on Lowtide Records, 126bpm, 4A"
{
  "artist": "Velra Kost",
  "title": "Night Bus",
  "remixer": "Mira Lund",
  "label": "Lowtide Records",
  "bpm": 126,
  "key": "4A"
}
```

### 4.5 Error analysis

The fine-tuned model got one record wrong:

```diff
  MESSAGE: 7B | 137 | Ostdrutor Kaka | Mirage Midnight | Umra Fenno Trax
- "label": "Umrana Fenno Trax"
+ "label": "Umra Fenno Trax"
```

This is a **copying error on a made-up word**. Nonsense words split into unusual tokens, and small
models sometimes garble them when copying. The pipe-separated template also gives the fewest context
clues. More training is not the right fix. A lookup against a catalog of known labels (RAG) would be,
because the correct label name is knowledge and not behaviour.

### 4.6 Cost

| | Base | Fine-tuned |
|---|---|---|
| Trainable parameters | — | 8.8M (1.75%) |
| Adapter size on disk | — | ~18 MB |
| Inference time, 60 messages | 14 s | 22 s |

The unmerged adapter adds extra matrix multiplications to every layer, which costs about 55% more
inference time. Merging the adapter into the base weights with `merge_and_unload()` removes that
overhead.

---

## 5. Limitations

> [!WARNING]
> These numbers measure **in-distribution** performance and should not be read as real-world accuracy.

- **The eval messages come from the same 8 templates as the training messages.** Only the names
  change. Real announcements are messier.
- **The baseline used a zero-shot prompt.** A few-shot prompt might close much of the gap without
  any training, and a fair comparison should include one.
- **The data is synthetic and the eval set is small** (n = 60). One error moves "all fields correct"
  by 1.7 points.
- **Decoding is greedy and the run used one seed,** so we report no variance.

## 6. Future work

- [ ] **Generalization:** hold 2 templates out of training and evaluate only on those.
- [ ] **A fair baseline:** compare against the base model with a 3–4 shot prompt.
- [ ] **Ablations:** try 1 epoch, $r \in \{4, 8\}$, and only the attention layers as targets.
- [ ] **RAG post-processing:** correct `label` against a catalog of known labels.
- [ ] **Scale:** try Qwen2.5-1.5B on the same 4 GB budget.
- [ ] **Preference tuning:** apply DPO to well-formed vs. malformed outputs.

---

## Appendix

<details>
<summary><b>A. Project layout</b></summary>

```text
tracks_finetune/
├── check_gpu.py      # checks that PyTorch can see and use the GPU
├── make_data.py      # generates the synthetic dataset
├── train.py          # QLoRA SFT with a per-step progress line and an ETA
├── eval.py           # base vs. fine-tuned comparison: metrics, per-field accuracy, examples
├── extract.py        # runs the fine-tuned model on one message and prints JSON
├── settings.py       # reads the TOML files in config/
├── config/           # every setting, one TOML file per concern (see Quick start)
├── data/
│   ├── train.jsonl   # 400 rows (prompt–completion format)
│   └── eval.jsonl    # 60 rows
├── outputs/          # the trained adapter (git-ignored, rebuilt by train.py)
├── pyproject.toml
└── uv.lock
```

One data row looks like this:

```json
{
  "prompt": [
    {"role": "system", "content": "Extract the track details from the message. Reply with JSON only, ..."},
    {"role": "user", "content": "Lodru Umsel - Haze Midnight (Torlo Ostdrudru Remix) [Fenostvex Anka Records] 118 BPM, key 11A"}
  ],
  "completion": [
    {"role": "assistant", "content": "{\"artist\": \"Lodru Umsel\", \"title\": \"Haze Midnight\", \"remixer\": \"Torlo Ostdrudru\", \"label\": \"Fenostvex Anka Records\", \"bpm\": 118, \"key\": \"11A\"}"}
  ]
}
```
</details>

<details>
<summary><b>B. Using the adapter from Python</b></summary>

```python
from peft import PeftModel

from eval import generate_all, parse
from settings import load
from train import load_quantized_model, load_tokenizer

model_config = load("model")
tokenizer = load_tokenizer(model_config, padding_side="left")
model = PeftModel.from_pretrained(load_quantized_model(model_config), load("paths")["adapter_dir"]).eval()

system_prompt = load("data")["system_prompt"]
messages = [
    "Velra Kost - Night Bus (Mira Lund Remix) [Lowtide Records] 126 BPM, key 4A",
    "Just dropped!! Glass Tide by Orna Vell. Label: Sundrift Audio. 122bpm / 9B",
]
prompts = [[{"role": "system", "content": system_prompt}, {"role": "user", "content": m}] for m in messages]
records = [parse(answer) for answer in generate_all(model, tokenizer, prompts, **load("generation"))]
```
</details>

<details>
<summary><b>C. Environment</b></summary>

| Component | Version |
|---|---|
| GPU | NVIDIA RTX A500 Laptop, 4 GB, compute capability 8.6 |
| Driver / CUDA | 595.99.02 / 13.2 (bundled with the PyTorch wheel) |
| torch | 2.15.0+cu132 |
| transformers | 5.24.1 |
| peft | 0.22.0 |
| trl | 1.19.0 |
| bitsandbytes | 0.50.2 |
| Lint | `uv run ruff check . && uv run ruff format --check .` |
</details>

<details>
<summary><b>D. Full training log</b></summary>

The `gradient_checkpointing` deprecation warning in this log has since been fixed. The config now
uses `activation_checkpointing`. The PEFT warning about a missing config file only appears in
offline mode and is harmless.

```console
$ HF_HUB_OFFLINE=1 uv run train.py
Loading weights: 100%|██████████████████████████████████████████| 290/290 [00:00<00:00, 895.94it/s]
/home/fudo/code/lora/.venv/lib/python3.14/site-packages/transformers/training_args.py:1541: FutureWarning: `gradient_checkpointing` is deprecated and will be removed in v6. Use `activation_checkpointing` instead.
  warnings.warn(f"`{old}` is deprecated and will be removed in v6. Use `{new}` instead.", FutureWarning)
trainable params: 8,798,208 || all params: 502,830,976 || trainable%: 1.7497

Training for 50 steps (2 epochs).

step   1/50 [--------------------]   2% | epoch 0.04 | loss 0.2732 | elapsed 0:00:03 | left ~0:02:03
step   2/50 [#-------------------]   4% | epoch 0.08 | loss 0.1985 | elapsed 0:00:04 | left ~0:01:47
step   3/50 [#-------------------]   6% | epoch 0.12 | loss 0.0930 | elapsed 0:00:06 | left ~0:01:40
step   4/50 [##------------------]   8% | epoch 0.16 | loss 0.0694 | elapsed 0:00:08 | left ~0:01:35
step   5/50 [##------------------]  10% | epoch 0.20 | loss 0.0548 | elapsed 0:00:10 | left ~0:01:32
step   6/50 [##------------------]  12% | epoch 0.24 | loss 0.0288 | elapsed 0:00:12 | left ~0:01:29
step   7/50 [###-----------------]  14% | epoch 0.28 | loss 0.0159 | elapsed 0:00:14 | left ~0:01:27
step   8/50 [###-----------------]  16% | epoch 0.32 | loss 0.0266 | elapsed 0:00:16 | left ~0:01:24
step   9/50 [####----------------]  18% | epoch 0.36 | loss 0.0192 | elapsed 0:00:18 | left ~0:01:22
step  10/50 [####----------------]  20% | epoch 0.40 | loss 0.0068 | elapsed 0:00:20 | left ~0:01:19
step  11/50 [####----------------]  22% | epoch 0.44 | loss 0.0056 | elapsed 0:00:22 | left ~0:01:17
step  12/50 [#####---------------]  24% | epoch 0.48 | loss 0.0057 | elapsed 0:00:24 | left ~0:01:15
step  13/50 [#####---------------]  26% | epoch 0.52 | loss 0.0086 | elapsed 0:00:26 | left ~0:01:13
step  14/50 [######--------------]  28% | epoch 0.56 | loss 0.0027 | elapsed 0:00:28 | left ~0:01:11
step  15/50 [######--------------]  30% | epoch 0.60 | loss 0.0097 | elapsed 0:00:30 | left ~0:01:09
step  16/50 [######--------------]  32% | epoch 0.64 | loss 0.0020 | elapsed 0:00:32 | left ~0:01:07
step  17/50 [#######-------------]  34% | epoch 0.68 | loss 0.0104 | elapsed 0:00:33 | left ~0:01:05
step  18/50 [#######-------------]  36% | epoch 0.72 | loss 0.0022 | elapsed 0:00:35 | left ~0:01:03
step  19/50 [########------------]  38% | epoch 0.76 | loss 0.0048 | elapsed 0:00:37 | left ~0:01:01
step  20/50 [########------------]  40% | epoch 0.80 | loss 0.0015 | elapsed 0:00:39 | left ~0:00:59
step  21/50 [########------------]  42% | epoch 0.84 | loss 0.0035 | elapsed 0:00:41 | left ~0:00:57
step  22/50 [#########-----------]  44% | epoch 0.88 | loss 0.0006 | elapsed 0:00:43 | left ~0:00:55
step  23/50 [#########-----------]  46% | epoch 0.92 | loss 0.0018 | elapsed 0:00:45 | left ~0:00:53
step  24/50 [##########----------]  48% | epoch 0.96 | loss 0.0006 | elapsed 0:00:47 | left ~0:00:51
step  25/50 [##########----------]  50% | epoch 1.00 | loss 0.0159 | elapsed 0:00:49 | left ~0:00:49
  -> eval loss after epoch 1: 0.0019
step  26/50 [##########----------]  52% | epoch 1.04 | loss 0.0003 | elapsed 0:00:53 | left ~0:00:49
step  27/50 [###########---------]  54% | epoch 1.08 | loss 0.0004 | elapsed 0:00:55 | left ~0:00:47
step  28/50 [###########---------]  56% | epoch 1.12 | loss 0.0006 | elapsed 0:00:57 | left ~0:00:45
step  29/50 [############--------]  58% | epoch 1.16 | loss 0.0008 | elapsed 0:00:59 | left ~0:00:43
step  30/50 [############--------]  60% | epoch 1.20 | loss 0.0025 | elapsed 0:01:01 | left ~0:00:41
step  31/50 [############--------]  62% | epoch 1.24 | loss 0.0005 | elapsed 0:01:03 | left ~0:00:38
step  32/50 [#############-------]  64% | epoch 1.28 | loss 0.0019 | elapsed 0:01:05 | left ~0:00:36
step  33/50 [#############-------]  66% | epoch 1.32 | loss 0.0100 | elapsed 0:01:07 | left ~0:00:34
step  34/50 [##############------]  68% | epoch 1.36 | loss 0.0041 | elapsed 0:01:09 | left ~0:00:32
step  35/50 [##############------]  70% | epoch 1.40 | loss 0.0045 | elapsed 0:01:11 | left ~0:00:30
step  36/50 [##############------]  72% | epoch 1.44 | loss 0.0005 | elapsed 0:01:12 | left ~0:00:28
step  37/50 [###############-----]  74% | epoch 1.48 | loss 0.0028 | elapsed 0:01:14 | left ~0:00:26
step  38/50 [###############-----]  76% | epoch 1.52 | loss 0.0025 | elapsed 0:01:16 | left ~0:00:24
step  39/50 [################----]  78% | epoch 1.56 | loss 0.0005 | elapsed 0:01:18 | left ~0:00:22
step  40/50 [################----]  80% | epoch 1.60 | loss 0.0004 | elapsed 0:01:20 | left ~0:00:20
step  41/50 [################----]  82% | epoch 1.64 | loss 0.0292 | elapsed 0:01:22 | left ~0:00:18
step  42/50 [#################---]  84% | epoch 1.68 | loss 0.0045 | elapsed 0:01:24 | left ~0:00:16
step  43/50 [#################---]  86% | epoch 1.72 | loss 0.0011 | elapsed 0:01:26 | left ~0:00:14
step  44/50 [##################--]  88% | epoch 1.76 | loss 0.0016 | elapsed 0:01:28 | left ~0:00:12
step  45/50 [##################--]  90% | epoch 1.80 | loss 0.0007 | elapsed 0:01:30 | left ~0:00:10
step  46/50 [##################--]  92% | epoch 1.84 | loss 0.0028 | elapsed 0:01:32 | left ~0:00:08
step  47/50 [###################-]  94% | epoch 1.88 | loss 0.0004 | elapsed 0:01:34 | left ~0:00:06
step  48/50 [###################-]  96% | epoch 1.92 | loss 0.0038 | elapsed 0:01:36 | left ~0:00:04
step  49/50 [####################]  98% | epoch 1.96 | loss 0.0023 | elapsed 0:01:38 | left ~0:00:02
step  50/50 [####################] 100% | epoch 2.00 | loss 0.0007 | elapsed 0:01:40 | left ~0:00:00
  -> eval loss after epoch 2: 0.0020

Training took 0:01:42.
/home/fudo/code/lora/.venv/lib/python3.14/site-packages/peft/utils/save_and_load.py:364: UserWarning: Could not find a config file in Qwen/Qwen2.5-0.5B-Instruct - will assume that the vocabulary was not modified.
  warnings.warn(
Saved the LoRA adapter to outputs/qwen0.5b-tracks
```
</details>

<details>
<summary><b>E. Full evaluation log</b></summary>

The per-field block was added to `eval.py` after this run, so this log doesn't include it.
The per-field numbers are in [§4.2](#42-per-field-accuracy).

````console
$ HF_HUB_OFFLINE=1 uv run eval.py
Loading weights: 100%|██████████████████████████████████████████| 290/290 [00:00<00:00, 902.20it/s]
Base model: answered 0/60 messages (0s)
Base model: answered 8/60 messages (2s)
Base model: answered 16/60 messages (3s)
Base model: answered 24/60 messages (5s)
Base model: answered 32/60 messages (7s)
Base model: answered 40/60 messages (9s)
Base model: answered 48/60 messages (11s)
Base model: answered 56/60 messages (13s)
Base model: answered all 60 messages in 14s
Fine-tuned model: answered 0/60 messages (0s)
Fine-tuned model: answered 8/60 messages (3s)
Fine-tuned model: answered 16/60 messages (5s)
Fine-tuned model: answered 24/60 messages (8s)
Fine-tuned model: answered 32/60 messages (11s)
Fine-tuned model: answered 40/60 messages (14s)
Fine-tuned model: answered 48/60 messages (17s)
Fine-tuned model: answered 56/60 messages (19s)
Fine-tuned model: answered all 60 messages in 21s

                              base  fine-tuned   (out of 60)
answer is only JSON             41          60
JSON can be parsed              58          60
all fields correct               6          59
field accuracy                 54%        100%

A few examples:

MESSAGE:    Promo: Lolo Ummirfen – Neon Orbit. Release via Selra Ostfenum Trax. (129 BPM, 9B)
BASE:       {
  "artist": null,
  "title": "Neon Orbit",
  "remixer": null,
  "label": "Selra Ostfenuk Trax",
  "bpm": 129,
  "key": null
}
FINE-TUNED: {"artist": "Lolo Ummirfen", "title": "Neon Orbit", "remixer": null, "label": "Selra Ostfenum Trax", "bpm": 129, "key": "9B"}

MESSAGE:    Been playing Andru Selselno's Frequency all week. 123 BPM in 3A, out now on Kamir Music
BASE:       ```json
{
  "artist": null,
  "title": "Andru Selselno's Frequency",
  "remixer": null,
  "label": "Kamir Music",
  "bpm": 123,
  "key": "C"
}
```
FINE-TUNED: {"artist": "Andru Selselno", "title": "Frequency", "remixer": null, "label": "Kamir Music", "bpm": 123, "key": "3A"}

MESSAGE:    Been playing Druost Fennoost's Ritual Hollow all week. 126 BPM in 8B, out now on Mirostsel Ranovex Audio
BASE:       {
  "artist": null,
  "title": "Ritual Hollow",
  "remixer": null,
  "label": "Mirostsel Ranovex Audio",
  "bpm": 126,
  "key": "C"
}
FINE-TUNED: {"artist": "Druost Fennoost", "title": "Ritual Hollow", "remixer": null, "label": "Mirostsel Ranovex Audio", "bpm": 126, "key": "8B"}
````
</details>
