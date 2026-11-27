"""Loads every document into Postgres, chunks it and stores an embedding for each chunk.

It starts from empty tables each time, so it is safe to run again after changing the corpus
or config/chunking.toml.
"""

import json
import time
from pathlib import Path

from db import connect
from indexing import index_documents, store_links
from quiet import quiet_model_loading
from retrieval import load_embedder
from settings import load


def main() -> None:
    quiet_model_loading()
    paths, chunking, retrieval = load("paths"), load("chunking"), load("retrieval")
    documents = [json.loads(line) for line in Path(paths["documents_file"]).read_text().splitlines()]

    started = time.monotonic()
    embedder = load_embedder(retrieval)
    with connect() as conn:
        conn.execute("TRUNCATE documents, chunks, document_links RESTART IDENTITY")
        count = index_documents(conn, embedder, documents, **chunking)
        links = store_links(conn, documents)
        sizes = conn.execute(
            "SELECT round(avg(array_length(regexp_split_to_array(content, '\\s+'), 1))), "
            "pg_size_pretty(pg_total_relation_size('chunks')) FROM chunks"
        ).fetchone()

    elapsed = time.monotonic() - started
    print(f"Indexed {len(documents)} documents as {count} chunks, with {links} links, in {elapsed:.1f}s")
    print(f"Average chunk length: {sizes[0]} words. The chunks table with its indexes uses {sizes[1]}.")


if __name__ == "__main__":
    main()
