import csv
import io
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import requests
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from psycopg import sql
from pydantic import BaseModel


STATIC_DIR = Path(__file__).resolve().parent / "static"
POSTGRES_TABLE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
FORBIDDEN_POSTGRES_PASSWORDS = {"postgres", "password", "changeme", "change_me", "default", "example", "rag"}
REQUEST_TIMEOUT_SECONDS = 120


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if value is None or not value.strip():
        raise RuntimeError(f"Brak wymaganej zmiennej środowiskowej: {name}")
    return value.strip()


def required_url_env(name: str) -> str:
    value = required_env(name).rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise RuntimeError(f"Zmienna {name} musi być poprawnym adresem HTTP/HTTPS.")
    return value


def required_port_env(name: str) -> str:
    value = required_env(name)
    try:
        port = int(value)
    except ValueError as exc:
        raise RuntimeError(f"Zmienna {name} musi być liczbą portu.") from exc
    if port < 1 or port > 65535:
        raise RuntimeError(f"Zmienna {name} musi być portem z zakresu 1-65535.")
    return value


def required_table_env(name: str) -> str:
    value = required_env(name)
    if not POSTGRES_TABLE_PATTERN.fullmatch(value):
        raise RuntimeError(
            f"Zmienna {name} musi być prostą nazwą tabeli PostgreSQL "
            "złożoną z liter, cyfr i znaków podkreślenia."
        )
    return value


def required_password_env(name: str) -> str:
    value = required_env(name)
    lowered = value.lower()
    if lowered in FORBIDDEN_POSTGRES_PASSWORDS or lowered.startswith(("change_me", "changeme", "rag_example")):
        raise RuntimeError(f"Zmienna {name} ma zbyt słabą lub przykładową wartość.")
    return value


app = FastAPI(title="Lokalny RAG API (Bielik & EmbeddingGemma)")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def read_root():
    return FileResponse(STATIC_DIR / "index.html")


EMBEDDING_URL = required_url_env("EMBEDDING_URL")
LLM_URL = required_url_env("LLM_URL")
LLM_MODEL = required_env("LLM_MODEL")
EMBEDDING_MODEL = required_env("EMBEDDING_MODEL")

POSTGRES_HOST = required_env("POSTGRES_HOST")
POSTGRES_PORT = required_port_env("POSTGRES_PORT")
POSTGRES_DB = required_env("POSTGRES_DB")
POSTGRES_USER = required_env("POSTGRES_USER")
POSTGRES_PASSWORD = required_password_env("POSTGRES_PASSWORD")
POSTGRES_TABLE = required_table_env("POSTGRES_TABLE")
POSTGRES_DSN = os.environ.get(
    "POSTGRES_DSN",
    f"host={POSTGRES_HOST} port={POSTGRES_PORT} dbname={POSTGRES_DB} user={POSTGRES_USER} password={POSTGRES_PASSWORD}",
)


class AskRequest(BaseModel):
    query: str


def request_headers() -> dict[str, str]:
    return {"Content-Type": "application/json"}


def embedding_to_vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(str(value) for value in embedding) + "]"


def validate_embedding(raw_embedding: object) -> list[float]:
    if not isinstance(raw_embedding, list) or not raw_embedding:
        raise ValueError("Model embeddingowy zwrócił pusty lub niepoprawny wektor.")

    embedding: list[float] = []
    for value in raw_embedding:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Model embeddingowy zwrócił wektor z wartością nieliczbową.")
        embedding.append(float(value))
    return embedding


def get_postgres_connection() -> psycopg.Connection:
    return psycopg.connect(POSTGRES_DSN)


def ensure_postgres_schema() -> None:
    with get_postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(
                sql.SQL(
                    """
                    CREATE TABLE IF NOT EXISTS {} (
                        id TEXT PRIMARY KEY,
                        content TEXT NOT NULL,
                        embedding vector NOT NULL
                    )
                    """
                ).format(sql.Identifier(POSTGRES_TABLE))
            )


@app.on_event("startup")
def startup_checks() -> None:
    ensure_postgres_schema()


def get_embedding(text: str) -> list[float]:
    url = f"{EMBEDDING_URL}/api/embed"
    payload = {
        "model": EMBEDDING_MODEL,
        "input": text,
    }
    response = requests.post(url, json=payload, headers=request_headers(), timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    embeddings = response.json().get("embeddings")
    if not isinstance(embeddings, list) or not embeddings:
        raise ValueError("Model embeddingowy nie zwrócił pola embeddings.")
    return validate_embedding(embeddings[0])


def insert_rows_to_postgres(rows_to_insert: list[dict[str, object]]) -> None:
    if not rows_to_insert:
        return

    with get_postgres_connection() as conn:
        with conn.cursor() as cur:
            query = sql.SQL(
                """
                INSERT INTO {} (id, content, embedding)
                VALUES (%s, %s, %s::vector)
                ON CONFLICT (id) DO UPDATE
                SET content = EXCLUDED.content,
                    embedding = EXCLUDED.embedding
                """
            ).format(sql.Identifier(POSTGRES_TABLE))
            for row in rows_to_insert:
                cur.execute(
                    query,
                    (
                        row["id"],
                        row["content"],
                        embedding_to_vector_literal(row["embedding"]),
                    ),
                )


def search_context_in_postgres(query_embedding: list[float]) -> list[str]:
    vector_literal = embedding_to_vector_literal(query_embedding)
    with get_postgres_connection() as conn:
        with conn.cursor() as cur:
            query = sql.SQL(
                """
                SELECT content
                FROM {}
                ORDER BY embedding <=> %s::vector
                LIMIT 3
                """
            ).format(sql.Identifier(POSTGRES_TABLE))
            cur.execute(query, (vector_literal,))
            return [row[0] for row in cur.fetchall()]


def ask_llm(prompt: str) -> str:
    url = f"{LLM_URL}/api/chat"
    payload = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }
    response = requests.post(url, json=payload, headers=request_headers(), timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    answer = response.json().get("message", {}).get("content")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Model LLM zwrócił pustą lub niepoprawną odpowiedź.")
    return answer


@app.post("/ingest")
async def ingest_csv(file: UploadFile = File(...)):
    content = await file.read()
    try:
        csv_reader = csv.DictReader(io.StringIO(content.decode("utf-8")))
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Plik CSV musi być zakodowany jako UTF-8.") from exc

    if not csv_reader.fieldnames or not {"id", "text"}.issubset(csv_reader.fieldnames):
        raise HTTPException(status_code=400, detail="Plik CSV musi zawierać kolumny id oraz text.")

    rows_to_insert: list[dict[str, object]] = []
    skipped_count = 0

    for row in csv_reader:
        doc_id = (row.get("id") or "").strip()
        text = (row.get("text") or "").strip()

        if not doc_id or not text:
            skipped_count += 1
            continue

        try:
            embedding = get_embedding(text)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Błąd generowania embeddingu dla rekordu {doc_id}: {exc}") from exc

        rows_to_insert.append(
            {
                "id": doc_id,
                "content": text,
                "embedding": embedding,
            }
        )

    if not rows_to_insert:
        raise HTTPException(status_code=400, detail="Plik CSV nie zawiera poprawnych rekordów do importu.")

    try:
        insert_rows_to_postgres(rows_to_insert)
    except psycopg.Error as exc:
        raise HTTPException(status_code=500, detail=f"Błąd wstawiania do PostgreSQL: {exc}") from exc

    return {"status": "success", "inserted_count": len(rows_to_insert), "skipped_count": skipped_count}


@app.post("/ask")
async def ask_question(request_data: AskRequest):
    query = request_data.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Pole query nie może być puste.")

    try:
        query_embedding = get_embedding(query)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Błąd generowania wektora zapytania: {exc}") from exc

    try:
        context_docs = search_context_in_postgres(query_embedding)
    except psycopg.Error as exc:
        raise HTTPException(status_code=500, detail=f"Błąd przeszukiwania wektorowego w PostgreSQL: {exc}") from exc

    context_text = "\\n\\n".join(context_docs)

    prompt = (
        "Jesteś pomocnym asystentem odpowiadającym na pytania dotyczące zasad hotelowych. "
        "Odpowiedz na poniższe pytanie bazując TYLKO na dostarczonym kontekście.\\n\\n"
        f"KONTEKST:\\n{context_text}\\n\\n"
        f"PYTANIE:\\n{query}"
    )

    try:
        answer = ask_llm(prompt)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Błąd podczas komunikacji z modelem LLM: {exc}") from exc

    return {
        "answer": answer,
        "context_used": context_docs,
    }


@app.post("/ask_direct")
async def ask_direct(request_data: AskRequest):
    query = request_data.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Pole query nie może być puste.")

    prompt = f"Odpowiedz na poniższe pytanie w sposób jasny i zwięzły:\\n\\nPYTANIE:\\n{query}"

    try:
        answer = ask_llm(prompt)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Błąd podczas komunikacji z modelem LLM: {exc}") from exc

    return {"answer": answer}
