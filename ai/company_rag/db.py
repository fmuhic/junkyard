"""Opens a connection to the Postgres database that docker compose runs."""

import os
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from pgvector.psycopg import register_vector

ENV_FILE = Path(__file__).parent / ".env"


def connect() -> psycopg.Connection:
    """Connects with the credentials from .env. Real environment variables take precedence."""
    env = {**dotenv_values(ENV_FILE), **os.environ}
    conn = psycopg.connect(
        host="127.0.0.1",
        port=env["POSTGRES_PORT"],
        dbname=env["POSTGRES_DB"],
        user=env["POSTGRES_USER"],
        password=env["POSTGRES_PASSWORD"],
        autocommit=True,
    )
    register_vector(conn)
    return conn
