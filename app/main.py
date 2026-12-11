import json, uuid
from decimal import Decimal
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session as DBSession
from sqlalchemy import select

from app.database import get_db, engine, Base
from app.models import Session, Message, SessionUsage
from app.security import require_api_key
from app.llm import stream_chat_completion, chat_completion, LLMUnavailableError, count_tokens
from app.config import settings
from app.rate_limit import rate_limit

Base.metadata.create_all(bind=engine)
app = FastAPI(title="Chat App")

from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],            # dev only; restrict in production
    allow_methods=["*"],
    allow_headers=["*"],            # includes X-API-Key
)


# ---------------- Task 1 routes ----------------

@app.post("/sessions", status_code=201, dependencies=[Depends(require_api_key)])
def create_session(db: DBSession = Depends(get_db), api_key: str = Depends(require_api_key)):
    session = Session(api_key=api_key)          # changed: store which key owns it
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"id": str(session.id), "created_at": session.created_at.isoformat()}


@app.post("/sessions/{session_id}/messages", dependencies=[Depends(require_api_key)])
def send_message(session_id: uuid.UUID, body: dict, db: DBSession = Depends(get_db)):
    if not (session := db.get(Session, session_id)):
        raise HTTPException(404, "Session not found")
    user_text = (body.get("content") or "").strip()
    if not user_text:
        raise HTTPException(422, "'content' is required")

    db.add(Message(session_id=session.id, role="user",
                   content=user_text, tokens=count_tokens(user_text)))
    db.commit()

    history = db.execute(
        select(Message).where(Message.session_id == session.id).order_by(Message.created_at)
    ).scalars().all()

    try:
        reply_text = chat_completion(history)
    except LLMUnavailableError:
        raise HTTPException(503, "The assistant is temporarily unavailable. Please try again.")

    reply = Message(session_id=session.id, role="assistant",
                    content=reply_text, tokens=count_tokens(reply_text))
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return {"reply": reply_text, "reply_id": str(reply.id)}


@app.get("/sessions/{session_id}/messages", dependencies=[Depends(require_api_key)])
def get_messages(session_id: uuid.UUID, db: DBSession = Depends(get_db)):
    if not db.get(Session, session_id):
        raise HTTPException(404, "Session not found")
    messages = db.execute(
        select(Message).where(Message.session_id == session_id).order_by(Message.created_at)
    ).scalars().all()
    return [{"id": str(m.id), "role": m.role, "content": m.content,
             "tokens": m.tokens, "created_at": m.created_at.isoformat()} for m in messages]


@app.delete("/sessions/{session_id}", status_code=204, dependencies=[Depends(require_api_key)])
def delete_session(session_id: uuid.UUID, db: DBSession = Depends(get_db)):
    session = db.get(Session, session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    db.delete(session)
    db.commit()


# ---------------- Task 2: streaming chat ----------------

def _update_usage(db, session_id, input_tokens, output_tokens):
    usage = db.get(SessionUsage, session_id)
    if not usage:
        usage = SessionUsage(session_id=session_id)
        db.add(usage)
    usage.input_tokens += input_tokens
    usage.output_tokens += output_tokens
    usage.input_cost += (Decimal(input_tokens) / Decimal(1_000_000)
                         * Decimal(str(settings.input_cost_per_m)))
    usage.output_cost += (Decimal(output_tokens) / Decimal(1_000_000)
                          * Decimal(str(settings.output_cost_per_m)))
    usage.request_count += 1


@app.post("/sessions/{session_id}/chat", dependencies=[Depends(rate_limit)])
def chat(session_id: uuid.UUID, body: dict, db: DBSession = Depends(get_db),
         api_key: str = Depends(require_api_key)):
    session = db.get(Session, session_id)
    if not session or session.api_key != api_key:
        raise HTTPException(404, "Session not found")
    user_text = (body.get("content") or "").strip()
    if not user_text:
        raise HTTPException(422, "'content' is required")

    # 1. Store the user message
    db.add(Message(session_id=session.id, role="user",
                   content=user_text, tokens=count_tokens(user_text)))
    db.commit()

    # 2. Load FULL history; sliding window applied inside the LLM call
    history = db.execute(
        select(Message).where(Message.session_id == session.id).order_by(Message.created_at)
    ).scalars().all()

    # 3. Stream the answer
    def event_stream():
        full_reply = []
        try:
            for chunk in stream_chat_completion(history):
                if isinstance(chunk, dict):
                    usage = chunk["__usage__"]

                    # Save the reply (critical)
                    db.add(Message(session_id=session.id, role="assistant",
                                   content="".join(full_reply),
                                   tokens=usage["output_tokens"] or count_tokens("".join(full_reply))))
                    db.commit()

                    # Track usage (non-critical)
                    try:
                        _update_usage(db, session.id,
                                      usage.get("input_tokens") or 0,
                                      usage.get("output_tokens") or 0)
                        db.commit()
                    except Exception:
                        import traceback
                        traceback.print_exc()
                        db.rollback()

                    yield "data: " + json.dumps({"type": "done", "usage": usage}) + "\n\n"
                else:
                    full_reply.append(chunk)
                    yield "data: " + json.dumps({"type": "delta", "content": chunk}) + "\n\n"
        except LLMUnavailableError:
            yield "data: " + json.dumps({
                "type": "error",
                "detail": "The assistant is temporarily unavailable. Please try again in a moment."
            }) + "\n\n"
        except Exception:
            import traceback
            traceback.print_exc()
            db.rollback()
            yield "data: " + json.dumps({
                "type": "error",
                "detail": "Something went wrong. Please try again."
            }) + "\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")

@app.get("/sessions/{session_id}/usage", dependencies=[Depends(require_api_key)])
def get_usage(session_id: uuid.UUID, db: DBSession = Depends(get_db)):
    usage = db.get(SessionUsage, session_id)
    if not usage:
        raise HTTPException(404, "No usage recorded for this session")
    return {
        "session_id": str(session_id),
        "requests": usage.request_count,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "total_tokens": usage.input_tokens + usage.output_tokens,
        "input_cost_usd": float(usage.input_cost),
        "output_cost_usd": float(usage.output_cost),
        "total_cost_usd": float(usage.input_cost + usage.output_cost),
    }

app.mount("/", StaticFiles(directory="frontend", html=True), name="frontend")