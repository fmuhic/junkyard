"""Splits documents into chunks, embeds them and stores both in Postgres."""

import re

import psycopg
from sentence_transformers import SentenceTransformer


def split_sentences(body: str) -> list[str]:
    sentences = []
    for paragraph in body.split("\n\n"):
        sentences += [s for s in re.split(r"(?<=[.!?])\s+", paragraph.strip()) if s]
    return sentences


def chunk_header(document: dict) -> str:
    """Names the document at the top of every chunk.

    Many fact sentences don't name their policy. "Passwords must be at least 14 characters long."
    only makes sense next to "IT-201 Passwords and Accounts". The header keeps that context
    in the chunk, for keyword search, for vector search and for the model reading it.
    """
    # The effective date is left out on purpose. Old versions are filtered out before retrieval,
    # and a date like 2026-09-01 can look like the future to a model trained earlier.
    return f"Document: {document['title']}."


def chunk_document(document: dict, max_words: int, overlap_sentences: int) -> list[str]:
    """Packs whole sentences into chunks of at most max_words words, so no fact is cut in half."""
    chunks, current = [], []
    for sentence in split_sentences(document["body"]):
        if current and sum(len(s.split()) for s in current + [sentence]) > max_words:
            chunks.append(current)
            current = current[-overlap_sentences:] if overlap_sentences else []
        current.append(sentence)
    if current:
        chunks.append(current)
    header = chunk_header(document)
    return [f"{header}\n{' '.join(sentences)}" for sentences in chunks]


def index_documents(
    conn: psycopg.Connection,
    embedder: SentenceTransformer,
    documents: list[dict],
    *,
    max_words: int,
    overlap_sentences: int,
) -> int:
    """Inserts or replaces the documents and all their chunks. Returns the number of chunks written."""
    chunks = [
        (document["id"], position, text)
        for document in documents
        for position, text in enumerate(chunk_document(document, max_words, overlap_sentences))
    ]
    embeddings = embedder.encode([text for _, _, text in chunks], normalize_embeddings=True, batch_size=32)

    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO documents (id, entity, code, title, kind, department, version, effective_date, body)
            VALUES (%(id)s, %(entity)s, %(code)s, %(title)s, %(kind)s, %(department)s, %(version)s,
                    %(effective_date)s, %(body)s)
            ON CONFLICT (id) DO UPDATE SET body = EXCLUDED.body, title = EXCLUDED.title,
                effective_date = EXCLUDED.effective_date, version = EXCLUDED.version
            """,
            documents,
        )
        cur.execute("DELETE FROM chunks WHERE document_id = ANY(%s)", ([d["id"] for d in documents],))
        cur.executemany(
            "INSERT INTO chunks (document_id, position, content, embedding) VALUES (%s, %s, %s, %s)",
            [
                (doc_id, position, text, embedding)
                for (doc_id, position, text), embedding in zip(chunks, embeddings, strict=True)
            ],
        )
    return len(chunks)


def find_links(documents: list[dict]) -> list[tuple[str, str]]:
    """Returns (source, target) pairs where the source document mentions the target's entity.

    The entity must appear as a whole name. "Billing team" links, but "Billing teams" doesn't,
    and "svc-ledger-08" doesn't match inside "svc-ledger-08b".
    """
    links = []
    for target in documents:
        if not target["entity"]:
            continue
        pattern = re.compile(rf"(?<![\w-]){re.escape(target['entity'])}(?![\w-])")
        links += [
            (source["id"], target["id"])
            for source in documents
            if source["id"] != target["id"] and pattern.search(source["body"])
        ]
    return links


def store_links(conn: psycopg.Connection, documents: list[dict]) -> int:
    """Replaces all links between documents. Returns the number of links stored."""
    links = find_links(documents)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM document_links")
        cur.executemany("INSERT INTO document_links (source_id, target_id) VALUES (%s, %s)", links)
    return len(links)
