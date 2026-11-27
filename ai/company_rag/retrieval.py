"""The search strategies that the experiment compares. Each one returns chunk ids, best first."""

from dataclasses import dataclass

import psycopg
from psycopg import sql
from sentence_transformers import CrossEncoder, SentenceTransformer

# plainto_tsquery joins every word with AND, so a whole question would only match chunks that
# contain all of its words. Replacing AND with OR lets any shared word count, and the ranking
# then prefers chunks that share more of them.
KEYWORD_QUERY = (
    "(SELECT replace(plainto_tsquery('english', %(question)s)::text, ' & ', ' | ')::tsquery AS query)"
)

# "chunks" holds every chunk. "current_chunks" is a view without meeting notes and without old
# policy versions (see db/init.sql). Table names can't be query parameters, so only these two
# names are accepted.
SOURCES = {"chunks", "current_chunks"}


@dataclass(frozen=True)
class Chunk:
    id: int
    document_id: str
    content: str


def load_embedder(retrieval: dict) -> SentenceTransformer:
    return SentenceTransformer(retrieval["embedding_model"], device=retrieval["device"])


class Reranker:
    """A cross-encoder that remembers its scores, so each chunk is scored only once per question.

    Every call to the model has a fixed cost on top of the work itself. The evals rank the same
    candidates for several strategies, so scoring all of a question's candidates in one call and
    reusing the scores is several times faster than one call per strategy. The scores are the same.
    """

    def __init__(self, model: CrossEncoder):
        self.model = model
        self.scores: dict[tuple[str, int], float] = {}

    def score(self, question: str, chunks: list[Chunk]) -> list[float]:
        missing = list({c.id: c for c in chunks if (question, c.id) not in self.scores}.values())
        if missing:
            predicted = self.model.predict([(question, c.content) for c in missing])
            self.scores.update({(question, c.id): float(p) for c, p in zip(missing, predicted, strict=True)})
        return [self.scores[(question, c.id)] for c in chunks]


def load_reranker(retrieval: dict) -> Reranker:
    model = CrossEncoder(
        retrieval["reranker_model"],
        device=retrieval["device"],
        model_kwargs={"dtype": retrieval["reranker_dtype"]},
    )
    return Reranker(model)


def embed_questions(embedder: SentenceTransformer, questions: list[str], query_prefix: str):
    """Embeds all questions in one call, which is much faster than one call per question."""
    return embedder.encode([query_prefix + q for q in questions], normalize_embeddings=True, batch_size=64)


def table(source: str) -> sql.Identifier:
    if source not in SOURCES:
        raise ValueError(f"Unknown chunk source {source!r}. Use one of {sorted(SOURCES)}.")
    return sql.Identifier(source)


def keyword_search(conn: psycopg.Connection, question: str, limit: int, source: str = "chunks") -> list[int]:
    """Ranks chunks by Postgres full-text search. ts_rank_cd counts matching words, but it isn't BM25."""
    query = sql.SQL(
        "SELECT id FROM {source}, " + KEYWORD_QUERY + " AS search "
        "WHERE tsv @@ search.query ORDER BY ts_rank_cd(tsv, search.query) DESC, id LIMIT %(limit)s"
    ).format(source=table(source))
    rows = conn.execute(query, {"question": question, "limit": limit}).fetchall()
    return [row[0] for row in rows]


def vector_search(conn: psycopg.Connection, embedding, limit: int, source: str = "chunks") -> list[int]:
    """Ranks chunks by cosine distance between their embedding and the question's embedding."""
    query = sql.SQL("SELECT id FROM {source} ORDER BY embedding <=> %s LIMIT %s").format(source=table(source))
    return [row[0] for row in conn.execute(query, (embedding, limit)).fetchall()]


def hybrid_search(
    conn: psycopg.Connection, question: str, embedding, limit: int, rrf_k: int, source: str = "chunks"
) -> list[int]:
    """Fuses keyword and vector search with reciprocal rank fusion, in one SQL query.

    Each search contributes 1 / (rrf_k + rank) for every chunk it returns. A chunk that both
    searches rank highly beats a chunk that only one of them likes. Only the ranks matter, so
    the two very different kinds of scores never have to be compared directly.
    """
    query = sql.SQL(
        """
        WITH keyword AS (
            SELECT id, row_number() OVER (ORDER BY ts_rank_cd(tsv, search.query) DESC, id) AS rank
            FROM {source}, """
        + KEYWORD_QUERY
        + """ AS search
            WHERE tsv @@ search.query
            ORDER BY rank LIMIT %(limit)s
        ), semantic AS (
            SELECT id, row_number() OVER (ORDER BY embedding <=> %(embedding)s) AS rank
            FROM {source}
            ORDER BY rank LIMIT %(limit)s
        )
        SELECT coalesce(keyword.id, semantic.id) AS id,
               coalesce(1.0 / (%(rrf_k)s + keyword.rank), 0)
               + coalesce(1.0 / (%(rrf_k)s + semantic.rank), 0) AS score
        FROM keyword FULL OUTER JOIN semantic ON keyword.id = semantic.id
        ORDER BY score DESC, id
        LIMIT %(limit)s
        """
    ).format(source=table(source))
    params = {"question": question, "embedding": embedding, "limit": limit, "rrf_k": rrf_k}
    return [row[0] for row in conn.execute(query, params).fetchall()]


def linked_chunks(conn: psycopg.Connection, document_id: str, source: str = "chunks") -> list[int]:
    """Returns the chunks of every document that the given document links to."""
    query = sql.SQL(
        "SELECT c.id FROM {source} AS c JOIN document_links AS l ON l.target_id = c.document_id "
        "WHERE l.source_id = %s ORDER BY c.id"
    ).format(source=table(source))
    return [row[0] for row in conn.execute(query, (document_id,)).fetchall()]


def rerank(reranker: Reranker, question: str, chunks: list[Chunk]) -> list[int]:
    """Reorders chunks with a cross-encoder, which reads the question and each chunk together.

    That is slower than comparing two precomputed embeddings, which is why it only sees
    the few candidates that the cheaper searches found.
    """
    if not chunks:
        return []
    scores = reranker.score(question, chunks)
    ranked = sorted(zip(scores, chunks, strict=True), key=lambda pair: -pair[0])
    return [chunk.id for _, chunk in ranked]


def search(
    conn: psycopg.Connection,
    reranker: Reranker,
    question: str,
    embedding,
    retrieval: dict,
    *,
    current_only: bool = False,
    follow_links: bool = False,
) -> list[int]:
    """Runs the full pipeline, hybrid search and then reranking, and returns the ranked chunk ids.

    current_only searches only current_chunks, without meeting notes and old policy versions.

    follow_links answers questions that need two documents. For "Who leads the team that owns
    svc-ledger-08?", the top result is the runbook, which says the Billing team owns the service.
    The runbook links to the Billing team handbook, and two of that handbook's chunks join the
    passages. One is the chunk the reranker likes best. The other is the best chunk that doesn't
    mention svc-ledger-08 again. Chunks that repeat the service name mostly point back to where
    we came from, while the team lead is usually named elsewhere. Both picks are needed:
    a team's escalation channel happens to share a chunk with its list of services.
    The two picks take the last two of the top_k passage slots.
    """
    source = "current_chunks" if current_only else "chunks"
    candidates = hybrid_search(conn, question, embedding, retrieval["candidates"], retrieval["rrf_k"], source)
    ranked = rerank(reranker, question, fetch_chunks(conn, candidates))
    if not follow_links or not ranked:
        return ranked

    top_document = fetch_chunks(conn, ranked[:1])[0].document_id
    entity = conn.execute("SELECT entity FROM documents WHERE id = %s", (top_document,)).fetchone()[0]
    linked = [c for c in fetch_chunks(conn, linked_chunks(conn, top_document, source)) if c.id != ranked[0]]
    if not linked:
        return ranked
    picks = [rerank(reranker, question, linked)[0]]
    new_information = [c for c in linked if not entity or entity not in c.content]
    if new_information:
        best_new = rerank(reranker, question, new_information)[0]
        if best_new not in picks:
            picks.append(best_new)
    head = [c for c in ranked if c not in picks][: retrieval["top_k"] - len(picks)]
    return head + picks + [c for c in ranked if c not in head and c not in picks]


def score_candidates(
    conn: psycopg.Connection, reranker: Reranker, question: str, embedding, retrieval: dict
) -> None:
    """Scores the candidates from both chunk sources in one reranker call.

    Every later ranking of this question, with or without filters, then reuses these scores.
    """
    ids = {
        chunk_id
        for source in sorted(SOURCES)
        for chunk_id in hybrid_search(
            conn, question, embedding, retrieval["candidates"], retrieval["rrf_k"], source
        )
    }
    reranker.score(question, fetch_chunks(conn, sorted(ids)))


def fetch_chunks(conn: psycopg.Connection, ids: list[int]) -> list[Chunk]:
    """Returns the chunks in the same order as the ids."""
    rows = conn.execute("SELECT id, document_id, content FROM chunks WHERE id = ANY(%s)", (ids,)).fetchall()
    by_id = {row[0]: Chunk(*row) for row in rows}
    return [by_id[i] for i in ids]


def gold_chunks(conn: psycopg.Connection, question: dict) -> list[set[int]]:
    """Returns, for each evidence sentence of a question, the chunks that contain it.

    A sentence can be in two chunks because consecutive chunks overlap by a sentence.
    A multi-hop question has two evidence sentences, and retrieval needs to find both.
    """
    gold = []
    for evidence in question["evidence"]:
        rows = conn.execute(
            "SELECT id FROM chunks WHERE document_id = %s AND strpos(content, %s) > 0",
            (evidence["document_id"], evidence["sentence"]),
        ).fetchall()
        gold.append({row[0] for row in rows})
    return gold
