Chat Application

A chat backend (FastAPI + PostgreSQL + Groq `gpt-oss`) with streaming responses,
per-key rate limiting, token/cost tracking, and a simple web frontend.

## Architecture

```Markdown
Browser (frontend/index.html)
   |  X-API-Key header, fetch streaming (ReadableStream)
   v
FastAPI (app/main.py)  -->  API-key auth dependency (app/security.py)
   |                          \-> rate limiter per key/hour (app/rate_limit.py)
   |-> SQLAlchemy models (app/models.py)
   |      sessions --< messages ; session_usage (tokens + cost)
   |-> Groq API (app/llm.py, OpenAI-compatible SDK)
   |      retries with tenacity, sliding-window history (last N messages)
   \-> StreamingResponse (SSE) back to the browser
```

- **Full history is loaded from PostgreSQL for every LLM call**; a sliding
  window (`SLIDING_WINDOW_SIZE`) trims what is sent to the model.
- **Streaming:** the user message is stored first; the assistant reply streams
  to the client chunk-by-chunk and is persisted (with real token usage) at the
  end of the stream.
- **Rate limiting:** DB-backed - max `RATE_LIMIT_MESSAGES` messages per API key
  per hour. Exceeding it returns `429 {"detail": "Rate limit exceeded"}` with a
  `Retry-After` header.
- **Cost tracking:** input/output tokens are taken from Groq's usage response,
  priced via `INPUT_COST_PER_M` / `OUTPUT_COST_PER_M`, and aggregated per
  session in the `session_usage` table.

## Project Structure

```Markdown
.
├── app/
│   ├── __init__.py
│   ├── config.py        # settings loaded from .env (pydantic-settings)
│   ├── database.py      # SQLAlchemy engine + session factory
│   ├── models.py        # sessions, messages, session_usage tables
│   ├── security.py      # API-key auth dependency
│   ├── rate_limit.py    # per-key hourly rate limiter (429 + Retry-After)
│   ├── llm.py           # Groq client, streaming, retries, sliding window
│   └── main.py          # FastAPI routes + static frontend serving
├── frontend/
│   └── index.html       # chat UI (sessions list, streaming, error banners)
├── tests/
│   └── test_api.py      # auth, isolation, rate limit, mocked streaming
├── .env.example
└── requirements.txt
```

## Setup

```bash
python -m venv venv
venv\Scripts\activate            # Windows   (source venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
copy .env.example .env           # then fill in real values
```

Create the database (psql or pgAdmin Query Tool):

```sql
CREATE USER chat_user WITH PASSWORD 'chat_pass';
CREATE DATABASE chat_db OWNER chat_user;
GRANT ALL PRIVILEGES ON DATABASE chat_db TO chat_user;
```

Tables are created automatically on first app start
(`Base.metadata.create_all`).

## Run

```bash
uvicorn app.main:app --reload    # API + frontend at http://127.0.0.1:8000
pytest tests/ --cov=app          # run tests with coverage
```

Open http://127.0.0.1:8000/ in a browser, click the gear icon, paste your
`API_KEY` value (stored only in browser localStorage), and start chatting.

## Environment Variables (.env.example)

```env
DATABASE_URL=postgresql+psycopg2://chat_user:chat_pass@localhost:5432/chat_db
API_KEY=change-me-to-a-strong-key
GROQ_API_KEY=gsk_...
LLM_MODEL=openai/gpt-oss-20b
SLIDING_WINDOW_SIZE=20
RATE_LIMIT_MESSAGES=20
RATE_LIMIT_WINDOW_MINUTES=60
INPUT_COST_PER_M=0.10
OUTPUT_COST_PER_M=0.50
```

## API

All routes require the header `X-API-Key: <your key>`.
Unauthorized requests return `401`; unknown or foreign sessions return `404`.

| Method | Path                        | Description                                                 |
| ------ | --------------------------- | ----------------------------------------------------------- |
| POST   | `/sessions`               | Create a chat session (201)                                 |
| POST   | `/sessions/{id}/messages` | Send a message, receive the full reply (non-streaming)      |
| GET    | `/sessions/{id}/messages` | Full message history for the session                        |
| DELETE | `/sessions/{id}`          | Delete the session and its messages (cascade)               |
| POST   | `/sessions/{id}/chat`     | Streaming chat (SSE events: `delta`, `done`, `error`) |
| GET    | `/sessions/{id}/usage`    | Token + cost report for the session                         |

### Rate limit

Maximum `RATE_LIMIT_MESSAGES` (default 20) messages per API key per hour,
counted across all of the key's sessions. Response when exceeded:

```Markdown
HTTP/1.1 429 Too Many Requests
Retry-After: 3540

{"detail": "Rate limit exceeded"}
```

### Streaming format (POST /sessions//chat)

```Markdown
data: {"type": "delta", "content": "Once"}
data: {"type": "delta", "content": " upon"}
data: {"type": "done", "usage": {"input_tokens": 42, "output_tokens": 130}}
```

Errors inside the stream: `{"type": "error", "detail": "friendly message"}`.

## Error Handling

- LLM calls are retried with **tenacity** (3 attempts, exponential backoff)
  for transient Groq/API errors.
- If the LLM stays unavailable, the client receives a friendly error event in
  the stream and the UI shows a clear banner - no stack traces, no lost user
  messages.

## Tests

```bash
pytest tests/ --cov=app --cov-report=term-missing
```

Coverage includes:

- **Auth** - missing / wrong / valid API keys (401 / 201)
- **Session isolation** - sessions and API keys cannot see each other's data
- **Rate limiting** - 429 + `Retry-After` after the limit, per key per hour
- **Mocked streaming reply** - deltas, persistence, token usage, cost report,
  and LLM-down friendly error (Groq is mocked; no real API calls)

Coverage target: **>= 80%**.

## Tech Stack

FastAPI, SQLAlchemy (psycopg2), PostgreSQL, Groq API (`openai/gpt-oss-20b`
via the OpenAI-compatible SDK), tenacity, pytest, plain HTML/JS frontend.
