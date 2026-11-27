# Retrieval-Augmented Question Answering over a Company Handbook

*A reproducible RAG study on Postgres and pgvector, which runs on a 4 GB laptop GPU in under two minutes.*

![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Postgres](https://img.shields.io/badge/Postgres-17-4169E1?logo=postgresql&logoColor=white)
![pgvector](https://img.shields.io/badge/pgvector-0.8.2-336791)
![Docker](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)
![Model](https://img.shields.io/badge/generator-Qwen2.5--1.5B--Instruct-7B3FE4)
![Embeddings](https://img.shields.io/badge/embeddings-bge--small--en--v1.5-F59E0B)
![GPU](https://img.shields.io/badge/GPU-RTX%20A500%204%20GB-76B900?logo=nvidia&logoColor=white)

> **Abstract.** A language model can't answer questions about an organisation it has never seen.
> We generate the handbook of a fictional company, *Halvard Systems*: 76 documents and 69k words of
> policies, office guides, team handbooks, service runbooks and product sheets. We then ask
> Qwen2.5-1.5B-Instruct 96 questions of six types about it. The full pipeline combines hybrid
> keyword and vector search, cross-encoder reranking, SQL filters for outdated and non-binding
> documents, link-following between documents, and a grounding check. It runs entirely in one
> Postgres database with pgvector. Against a standard hybrid RAG baseline, the full pipeline raises
> **answerable accuracy from 55% to 76%** and overall accuracy from 55% to 80%. It cuts the
> **hallucination rate from 28% to 9%**, refuses **every** unanswerable question, and eliminates outdated
> answers. It reaches 94% of the accuracy of an oracle that is handed the evidence directly (76% vs.
> 81%), and the whole evaluation runs in under two minutes.

---

## Quick start

```sh
cp .env.example .env                         # local database credentials (first time only)
docker compose up -d                         # Postgres + pgvector, and Adminer on localhost:8080
uv sync                                      # create .venv from uv.lock
HF_HUB_OFFLINE=1 uv run build_index.py       # chunk, embed, link and store the corpus (~10 s)
HF_HUB_OFFLINE=1 uv run eval_retrieval.py    # retrieval only, without the language model
HF_HUB_OFFLINE=1 uv run eval_answers.py      # closed book vs. baseline RAG vs. full pipeline (~2 min)
HF_HUB_OFFLINE=1 uv run eval_answers.py --systems oracle    # the ceiling: perfect retrieval
HF_HUB_OFFLINE=1 uv run ask.py "How many vacation days do employees in Lisbon get?"
HF_HUB_OFFLINE=1 uv run freshness_demo.py    # change one fact, re-index one document, ask again
```

> [!TIP]
> The models (about 4.5 GB) must be downloaded once, with the network on:
> ```sh
> uv run hf download BAAI/bge-small-en-v1.5
> uv run hf download BAAI/bge-reranker-base --include "*.json" --include "model.safetensors" --include "sentencepiece.bpe.model"
> uv run hf download Qwen/Qwen2.5-1.5B-Instruct --include "*.json" --include "*.safetensors" --include "merges.txt"
> ```
> After that, `HF_HUB_OFFLINE=1` skips the Hugging Face Hub checks that otherwise slow every model load.

> [!IMPORTANT]
> Postgres runs [`db/init.sql`](db/init.sql) only when the database is first created. After a schema
> change, recreate it with `docker compose down -v && docker compose up -d`, then run `build_index.py`.

### Configuration

Every setting lives in a TOML file under [`config/`](config/). Each script reads the files it needs
in `main()` and passes the values on as arguments, so importing a module never reads config.
Database credentials live in `.env`, which Docker Compose and the scripts share.

| File | Contents |
|---|---|
| `paths.toml` | the data files and the outputs folder |
| `corpus.toml` | the random seed, document length, question counts per type, and the vocabulary |
| `policies.toml` | the 14 policies: their possible values, the sentence that states each one, and its questions |
| `chunking.toml` | the chunk size in words and the sentence overlap |
| `retrieval.toml` | the embedding and reranker models, `top_k`, the candidate count, `rrf_k`, recall cutoffs |
| `model.toml` | the generator model, its revision and 4-bit quantization |
| `generation.toml` | batch size, answer length, the grounding check, and both system prompts |
| `eval.toml` | the systems `eval_answers.py` runs by default, and how many examples it prints |
| `freshness.toml` | the document, fact and question that the freshness demo changes |

---

## 1. Background

### 1.1 Retrieval-augmented generation

RAG gives a model knowledge at question time. Relevant passages are retrieved from a document store
and placed in the prompt, and the model answers from them. Updating the knowledge means updating a
row, not the model, and every answer can cite its source. The typical failure is the reverse of a
model on its own. Instead of not knowing, the model answers confidently from the *wrong* passages.

### 1.2 Search

- **Keyword search** matches the words themselves. It's strong on exact identifiers like
  `svc-ledger-08`, and weak when the question uses other words than the document. We use Postgres
  full-text search. Its ranking, `ts_rank_cd`, counts matching words but is not BM25.
- **Vector search** compares meaning. Every chunk and question becomes a 384-dimensional embedding,
  and pgvector ranks chunks by cosine distance (`<=>`).
- **Hybrid search** fuses both rankings with reciprocal rank fusion (RRF). Only ranks are used, so the
  two kinds of scores never have to be compared directly:

$$
\text{score}(c) = \sum_{\text{list}} \frac{1}{k_{\text{rrf}} + \text{rank}_{\text{list}}(c)}, \qquad k_{\text{rrf}} = 60
$$

- **Reranking** reads the question and each candidate together with a cross-encoder. It's more accurate
  than comparing separate embeddings, but slower, so it only sees the top hybrid candidates.

### 1.3 Why Postgres

One database holds the documents, chunks, links between documents, the keyword index (`tsvector`
with GIN) and the vector index (`vector(384)` with HNSW). Every retrieval step is a SQL query that
can be inspected in Adminer, and filters such as "newest version only" are ordinary SQL.

---

## 2. Task and goals

### 2.1 The corpus

| Kind | Documents | Example facts |
|---|---:|---|
| Office guides | 6 | manager, opening year, headcount, remote days, parental leave, vacation days |
| Team handbooks | 10 | lead, office, size, on-call rotation, escalation channel, owned services |
| Service runbooks | 30 | owning team, language, tier, availability target, escalation timeout |
| Product sheets | 8 | SKU, price per seat, launch year, product manager, seat limit |
| Policies | 18 | 14 policies such as `IT-201` and `FIN-301`. Four of them have a **version 2** that changes the values. |
| Meeting notes | 4 | **distractors:** proposals such as "raise the hotel limit" that were never adopted |

The corpus has 69,284 words, which becomes 717 chunks of at most 120 words. That's far too much to
paste into a single prompt for a 1.5B model.

> [!NOTE]
> **All data is synthetic.** Halvard Systems, its people, services and products are generated by
> [`make_corpus.py`](make_corpus.py) from a seeded table of facts ([`data/facts.json`](data/facts.json)).
> Any resemblance to real names is coincidence. Because the model can't know any of it, a
> closed-book model has nothing to fall back on.

### 2.2 Questions (96, 16 per type)

| Type | Example | What it tests |
|---|---|---|
| `single_fact` | *Up to what yearly license cost, in EUR, can a team lead approve software?* | the basic lookup |
| `paraphrased` | *How many users can share one Halvard Quarry workspace at most?* (the document says "seats") | meaning, not words |
| `identifier` | *What is the availability target for svc-consent-09?* | exact codes |
| `multi_hop` | *Who leads the team that owns svc-consent-09?* (runbook → team handbook) | combining two documents |
| `unanswerable` | *Who is the office manager in Oslo?* (there's no Oslo office) | refusing instead of inventing |
| `updated` | *What is the accessory budget per employee, in EUR?* (version 2 changed it) | conflicting versions |

Every answer is a value from the fact table, so grading is exact. Each question also stores the
sentence and document that contain its answer, which is how retrieval is scored.

### 2.3 Goals

| Goal | Measured by |
|---|---|
| **Knowledge:** answer questions the model can't know | answerable accuracy |
| **Honesty:** refuse instead of inventing | hallucination rate, correct refusals |
| **Attribution:** cite the passage with the evidence | citation accuracy |
| **Diagnosis:** attribute every error to retrieval or to reading | recall@k, and the gap to the oracle |
| **Freshness:** use a changed fact immediately | the freshness demo |
| **Budget:** run on a 4 GB GPU in under two minutes | the printed timings |

---

## 3. Method

### 3.1 The full pipeline

```mermaid
flowchart LR
    Q([question]):::q --> H[hybrid search<br/>keyword + vector, RRF]:::ret
    H --> R[rerank<br/>bge-reranker]:::ret
    R --> L[follow links<br/>from the top document]:::ret
    L --> G{grounding<br/>check}:::chk
    G -- a name is missing --> N([NOT FOUND]):::q
    G -- grounded --> M[Qwen2.5-1.5B<br/>4-bit]:::gen
    M --> A([answer + citation]):::q
    DB[(Postgres<br/>current_chunks view<br/>document_links)]:::db -.-> H
    DB -.-> L
    classDef q fill:#57606a,stroke:#57606a,color:#fff
    classDef ret fill:#1f6feb,stroke:#1f6feb,color:#fff
    classDef chk fill:#bf8700,stroke:#bf8700,color:#fff
    classDef gen fill:#8250df,stroke:#8250df,color:#fff
    classDef db fill:#2da44e,stroke:#2da44e,color:#fff
```

1. **Chunking.** Documents are split into sentences, and whole sentences are packed into chunks of at most
   120 words, with one sentence of overlap. A fact is never cut in half. Every chunk starts with the
   name of its document (`Document: FIN-301 Travel and Expenses (version 2).`), because many fact
   sentences don't name their policy.
2. **Filtering in SQL.** Retrieval reads from the `current_chunks` view, which leaves out meeting notes
   and every policy version except the newest. The database decides which version is current. The model doesn't have to.
3. **Hybrid search and reranking.** Keyword and vector search each return 20 candidates. RRF fuses them,
   and a cross-encoder reranks them, all of it in one SQL query plus one reranker call.
4. **Link-following.** At index time, a document links to every document whose subject it mentions.
   For example, "owned by the Billing team" links a runbook to the Billing team handbook. At query
   time, two chunks from the documents linked to the top result fill the last two passage slots.
   One is the chunk the reranker scores highest. The other is the best chunk that doesn't mention the
   top document's subject again, because chunks that repeat `svc-ledger-08` mostly point back to the
   runbook, while the team lead is named elsewhere. This needs no extra model call.
5. **Grounding check.** If the question names an office, team, service, product or policy code that
   no retrieved passage mentions, the answer is `NOT FOUND` without calling the model. On the
   96 questions, the check never fires when the evidence is retrieved.
6. **Answering.** The model gets the top 4 passages and a short instruction: answer in one sentence,
   cite the passage number, copy names, codes and channel names exactly, and reply `NOT FOUND` when the
   passages don't contain the answer. Example answers in the prompt are avoided on purpose. A 1.5B
   model copies them into its replies.
7. **A second attempt for failed answers.** When the model answers `NOT FOUND`, or with nothing but a
   citation such as `[1]`, the question is asked again with only the top passage, if that passage
   passes the grounding check. Small models often
   give up when the evidence is surrounded by other passages, even though they answer correctly from
   the evidence alone. Only refused questions are asked again, which costs about 6 seconds.

### 3.2 Systems compared

| System | Passages | Role |
|---|---|---|
| **Closed book** | none | what the model knows on its own |
| **Baseline RAG** | hybrid search + reranking over all chunks, top 4 | a standard hybrid RAG setup |
| **Full pipeline** | steps 1–7 above | the system this study proposes |
| **Oracle** | the chunks that contain the evidence | the ceiling: perfect retrieval |

All systems use the same model, prompt and greedy decoding.

### 3.3 Metrics

| Metric | Definition |
|---|---|
| recall@k | the share of answerable questions with **every** evidence sentence in the top k chunks |
| MRR | the mean of 1 / rank of the first chunk that contains evidence |
| answerable accuracy | the expected value appears in the answer. Numbers compare as numbers, names as whole words. |
| hallucination rate | a wrong answer instead of a refusal, over all questions |
| correct refusals | the share of unanswerable questions answered with `NOT FOUND` |
| needless refusals | the share of answerable questions answered with `NOT FOUND` |
| outdated answers | `updated` questions answered with the version 1 value |
| citation accuracy | the share of correct answers whose cited passage contains the evidence |

### 3.4 Setup

| Setting | Value | | Setting | Value |
|---|---|---|---|---|
| Generator | Qwen2.5-1.5B-Instruct, 4-bit NF4 | | Chunk size | ≤ 120 words, 1 sentence overlap |
| Embeddings | bge-small-en-v1.5 (384-d) | | Passages per prompt | 4 |
| Reranker | bge-reranker-base, fp16 | | Hybrid candidates | 20 per search |
| Database | Postgres 17 + pgvector 0.8.2 | | RRF k | 60 |
| Decoding | greedy, ≤ 40 new tokens | | Batch size | 16, sorted by prompt length |

---

## 4. Results

The closed book, baseline and full-pipeline results come from one run of 96 questions, with the same
model, prompt and greedy decoding for every system. That run took **1 min 38 s** on the RTX A500.
The oracle comes from a separate run with
the same model and prompt.

### 4.1 Retrieval (80 answerable questions)

Each row adds one component to the row above it.

| Strategy | recall@1 | recall@3 | recall@5 | recall@10 | MRR |
|---|---:|---:|---:|---:|---:|
| keyword (Postgres FTS) | 30% | 70% | 76% | 76% | 0.63 |
| vector (pgvector) | 52% | 75% | 80% | 85% | 0.79 |
| hybrid (RRF) | 52% | 75% | 80% | 86% | 0.80 |
| + rerank (baseline RAG) | 65% | **82%** | 84% | 85% | 0.90 |
| + filters | **74%** | 81% | 84% | 85% | **0.94** |
| **+ links (full pipeline)** | **74%** | 81% | **95%** | **96%** | 0.93 |

| recall@4 by type | identifier | multi_hop | paraphrased | single_fact | updated |
|---|---:|---:|---:|---:|---:|
| baseline RAG | 100% | 25% | 94% | 100% | 100% |
| **full pipeline** | 100% | 🟩 **81%** | 88% | 100% | 100% |

- **Reranking** gives the largest gain in early precision (recall@1 52% → 65%).
- **Filtering** puts the right chunk first more often (recall@1 65% → 74%), because meeting notes and
  old versions no longer compete for the top spot.
- **Link-following** more than triples multi-hop recall (25% → 81%) and lifts recall@5 to 95%.

### 4.2 Answers (96 questions)

| Metric | Closed book | Baseline RAG | **Full pipeline** | Oracle |
|---|---:|---:|---:|---:|
| overall accuracy | 17% | 55% | 🟩 **80%** | 78% |
| answerable accuracy | 0% | 55% | 🟩 **76%** | 81% |
| hallucination rate | 3% | 28% | 🟩 **9%** | 11% |
| correct refusals | 100% | 56% | 🟩 **100%** | 62% |
| needless refusals | 96% | 20% | **12%** | 12% |
| outdated answers (of 16) | 0 | 3 | **0** | 0 |
| citation accuracy | — | 73% | 72% | 92% |

| Accuracy by type | Closed book | Baseline RAG | **Full pipeline** | Oracle |
|---|---:|---:|---:|---:|
| `single_fact` | 0% | 100% | 94% | 88% |
| `paraphrased` | 0% | 62% | **69%** | 75% |
| `identifier` | 0% | 88% | 88% | 94% |
| `multi_hop` | 0% | 0% | 🟩 **62%** | 81% |
| `unanswerable` | 100% | 56% | 🟩 **100%** | 62% |
| `updated` | 0% | 25% | 🟩 **69%** | 69% |

The closed-book model refuses almost everything, so its low hallucination rate means it knows nothing,
not that it's reliable. Against the baseline, the full pipeline answered 27 questions correctly that
the baseline got wrong (10 multi-hop, 7 unanswerable, 7 updated) and lost 3. It beats the oracle on overall
accuracy, because the grounding check refuses questions about things that don't exist, which the
oracle sometimes answers. On answerable questions it reaches 94% of the oracle's accuracy.

How much each answer-side step contributes, on the same 96 questions:

| Added to the retrieval pipeline | Answerable accuracy | Hallucination rate |
|---|---:|---:|
| grounding check | 54% | 10% |
| + second attempt for refusals | 68% | 14% |
| **+ exact names in the prompt, second attempt for bare citations** | **76%** | **9%** |

### 4.3 Where the remaining errors are

The full pipeline answered 19 of the 80 answerable questions incorrectly. For each one, we checked whether its evidence was among the passages:

| Cause | Errors | `NOT FOUND` | Wrong answer |
|---|---:|---:|---:|
| **Reading:** the evidence was retrieved | 14 | 9 | 5 |
| **Retrieval:** the evidence was missing | 5 | 1 | 4 |

```mermaid
pie showData
    title Full-pipeline errors on answerable questions (19 of 80)
    "Evidence retrieved, NOT FOUND" : 9
    "Evidence retrieved, wrong answer" : 5
    "Evidence missing, NOT FOUND" : 1
    "Evidence missing, wrong answer" : 4
```

- **Multi-hop questions** cause 6 of the 9 wrong answers. The model sometimes names the
  intermediate team instead of its lead or office.
- **Channel names are still fragile.** Answers that must start with `#`, like `#oncall-billing`, look
  like Markdown headings to a chat model. 3 of the 8 channel answers are now correct. The rest drop the `#` or give
  only a citation.

### 4.4 Freshness

`freshness_demo.py` raises the hotel limit in policy FIN-301 by 60 EUR, re-indexes only that
document, and asks again. Re-indexing its 9 chunks took **0.06 seconds**, and the next answer gave
the new value, with the current policy cited even though it was only the third passage. The same
change in a model's weights would need new training data and a training run.

### 4.5 Cost

| | |
|---|---|
| Index build (76 documents, 717 chunks, 79 links) | 9 s, 5.0 MB in Postgres |
| Retrieval per question (SQL) | about 15 ms for hybrid search |
| Evaluation of closed book, baseline and full pipeline on 96 questions | 1 min 38 s on an RTX A500 (4 GB) |

---

## 5. Limitations

> [!WARNING]
> The corpus is synthetic and regular. Real documents are messier, and real questions are vaguer.

- **The sample is small.** With 16 questions per type, one question moves a type's accuracy by about 6 points.
- **The questions come from templates.** Paraphrases are hand-written, but there are only a few per fact.
- **Keyword search is Postgres full-text search, not BM25.**
- **Grading checks that the value appears.** An answer that lists several candidate values can count as correct.
- **The grounding check matches names literally.** A question that spells a name differently from the documents is refused.

## 6. Future work

- [ ] **A stronger reader.** Qwen2.5-3B-Instruct in 4-bit fits the 4 GB GPU and should raise the 81% oracle ceiling.
- [ ] **Channel answers:** quote channel names in the documents, or match them without the `#` when grading, and measure which is fairer.
- [ ] **Multi-hop reading:** ask for the intermediate entity first, or check that the answer isn't the entity named in the question.
- [ ] **BM25:** swap the database image for ParadeDB and compare `ts_rank_cd` with real BM25.
- [ ] **Sweeps:** chunk size (60/120/240 words) and `top_k` (2/4/8).
- [ ] **A real corpus:** the same pipeline on an actual company wiki, with questions written by people.

---

## Appendix

<details>
<summary><b>A. Project layout</b></summary>

```text
company_rag/
├── docker-compose.yml   # Postgres 17 + pgvector 0.8.2, and Adminer
├── db/init.sql          # the schema: documents, chunks, document_links, and the current_chunks view
├── .env.example         # the credentials template (.env itself is git-ignored)
├── config/              # every setting, one TOML file per concern (see Configuration)
├── settings.py          # reads the TOML files in config/
├── make_corpus.py       # generates the fictional handbook and the questions from one fact table
├── indexing.py          # sentence-aware chunking, embedding, links, and writing to Postgres
├── retrieval.py         # keyword, vector and hybrid search in SQL, reranking, link-following
├── generation.py        # model loading, prompts, batched generation
├── pipeline.py          # the full pipeline: retrieval, grounding check, second attempt
├── grading.py           # scoring answers and summarizing metrics
├── db.py                # the database connection, using .env
├── quiet.py             # hides model-loading messages from huggingface_hub and transformers
├── build_index.py       # loads the corpus into Postgres
├── eval_retrieval.py    # recall@k and MRR for each retrieval component
├── eval_answers.py      # the systems compared on answers
├── ask.py               # answers one question with the full pipeline and shows its sources
├── freshness_demo.py    # changes one fact, re-indexes one document, asks again, restores it
├── data/
│   ├── facts.json       # the ground truth that everything is generated from
│   ├── documents.jsonl  # 76 documents
│   └── questions.jsonl  # 96 questions, with answers and evidence sentences
└── outputs/             # eval results (git-ignored)
```
</details>

<details>
<summary><b>B. Looking inside the database</b></summary>

Adminer runs at <http://localhost:8080>. Log in with system **PostgreSQL**, server **db**, and the
user, password and database from `.env`. You can also use `psql`:

```sh
docker compose exec db psql -U rag -d company_rag
```

```sql
-- The five chunks closest in meaning to a stored chunk.
SELECT id, document_id, left(content, 80)
FROM chunks
ORDER BY embedding <=> (SELECT embedding FROM chunks WHERE id = 1)
LIMIT 5;

-- The documents that one runbook links to.
SELECT target_id FROM document_links WHERE source_id = 'runbook-svc-consent-09';

-- How many chunks the current_chunks view leaves out.
SELECT (SELECT count(*) FROM chunks) - (SELECT count(*) FROM current_chunks) AS filtered_out;
```
</details>

<details>
<summary><b>C. Environment</b></summary>

| Component | Version |
|---|---|
| GPU | NVIDIA RTX A500 Laptop, 4 GB, compute capability 8.6 |
| Driver / CUDA | 595.99.02 / 13.2 (bundled with the PyTorch wheel) |
| Docker / Compose | 29.9.2 / 5.6.1 |
| Postgres / pgvector | 17 / 0.8.2 (`pgvector/pgvector:0.8.2-pg17`) |
| torch / transformers | 2.15.0 / 5.24.1 |
| sentence-transformers | 6.3.0 |
| psycopg / pgvector (Python) | 3.3.9 / 0.5.1 |
| Lint | `uv run ruff check . && uv run ruff format --check .` |
</details>
