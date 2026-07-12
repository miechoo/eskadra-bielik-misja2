# Eskadra Bielik - Misja 2 - lokalny RAG z Docker Compose

Lokalny przykład RAG uruchamiany na Windows 11 przez Docker Desktop. Stack składa się z FastAPI, Ollama z modelem Bielik, Ollama z modelem embeddingowym oraz PostgreSQL/pgvector. Projekt działa bez usług chmurowych, lokalnego Pythona i lokalnie instalowanego PostgreSQL.

## Architektura

- `orchestration` - API FastAPI i statyczny Web UI.
- `llm` - Ollama z modelem Bielik.
- `embedding-model` - Ollama z modelem EmbeddingGemma.
- `postgres` - PostgreSQL 16 z rozszerzeniem pgvector.
- `vector_store/hotel_rules.csv` - przykładowa baza wiedzy.

```mermaid
flowchart TD
    User([Użytkownik])
    UI["Web UI"]
    API["orchestration<br/>FastAPI"]
    Emb["embedding-model<br/>Ollama / EmbeddingGemma"]
    LLM["llm<br/>Ollama / Bielik"]
    CSV["hotel_rules.csv"]
    PG[("postgres<br/>PostgreSQL + pgvector")]

    User --> UI
    UI -->|"POST /ingest"| API
    UI -->|"POST /ask"| API
    UI -.->|"POST /ask_direct"| API

    API -->|"tekst dokumentu lub pytania"| Emb
    Emb -->|"embedding"| API
    CSV -->|"dane wejściowe"| API
    API -->|"zapis / wyszukiwanie wektorowe"| PG
    PG -->|"kontekst RAG"| API
    API -->|"prompt z kontekstem"| LLM
    API -.->|"prompt bez kontekstu"| LLM
    LLM -->|"odpowiedź"| API
    API --> UI
```

## Konfiguracja

Skopiuj przykład konfiguracji:

```powershell
Copy-Item .env.local.example .env
```

Przed startem ustaw własne `POSTGRES_PASSWORD` w `.env`. Projekt celowo blokuje start, jeśli hasło jest puste albo ma wartość przykładową, np. `CHANGE_ME...` albo `rag_example...`.

Minimalne wymagane zmienne:

```text
POSTGRES_DB=rag_example_db
POSTGRES_USER=rag_example_user
POSTGRES_PASSWORD=<wlasne-haslo>
POSTGRES_TABLE=hotel_rules
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_EXPOSED_PORT=5432
LLM_MODEL=SpeakLeash/bielik-4.5b-v3.0-instruct:Q8_0
EMBEDDING_MODEL=embeddinggemma:latest
```

Plik `.env` jest ignorowany przez Git i nie powinien trafić do repozytorium.

Jeśli PostgreSQL był już wcześniej uruchomiony z innym hasłem, usuń stary wolumen:

```powershell
docker compose down -v
```

## Uruchomienie

```powershell
.\start_local.ps1
```

Równoważnie:

```powershell
docker compose up --build -d
```

Pierwszy build może potrwać długo, bo obrazy Ollama pobierają modele wskazane w `.env`.

Status i logi:

```powershell
docker compose ps
docker compose logs orchestration --tail 100
```

UI:

```text
http://localhost:8080
```

Zatrzymanie:

```powershell
.\stop_local.ps1
```

## Test

Pełny test lokalny:

```powershell
.\test_local.ps1
```

Pojedyncze komendy:

```powershell
curl.exe -X POST "http://localhost:8080/ingest" -F "file=@vector_store/hotel_rules.csv"
```

```powershell
curl.exe -X POST "http://localhost:8080/ask" -H "Content-Type: application/json" -d '{"query":"Jak często powinien być mierzony poziom chloru w basenie?"}'
```

```powershell
curl.exe -X POST "http://localhost:8080/ask_direct" -H "Content-Type: application/json" -d '{"query":"Jak często powinien być mierzony poziom chloru w basenie?"}'
```

## API

- `GET /` - Web UI.
- `POST /ingest` - import CSV, generowanie embeddingów i zapis do PostgreSQL/pgvector.
- `POST /ask` - pytanie RAG: embedding pytania, wyszukiwanie kontekstu, odpowiedź Bielika.
- `POST /ask_direct` - pytanie bez RAG, tylko model Bielik.

CSV musi zawierać kolumny `id` oraz `text`.

## Zewnętrzny PostgreSQL

Domyślnie używany jest kontener `postgres`. Jeśli chcesz podłączyć bazę spoza Compose, ustaw:

```text
POSTGRES_HOST=host.docker.internal
POSTGRES_PORT=5432
```

Zewnętrzna baza musi mieć dostępne rozszerzenie `pgvector`. Aplikacja tworzy tabelę przy starcie, ale użytkownik bazy musi mieć uprawnienie do `CREATE EXTENSION`, jeśli rozszerzenie nie istnieje.
