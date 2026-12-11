import uuid
from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session as DBSession
from sqlalchemy import select

from app.database import get_db, engine, Base
from app.models import Session, Message
from app.security import require_api_key
from app.llm import chat_completion, count_tokens

Base.metadata.create_all(bind=engine)  # for production use Alembic migrations

app = FastAPI(title="Chat App")

# ---------- POST /sessions ----------
@app.post("/sessions", status_code=201, dependencies=[Depends(require_api_key)])
def create_session(db: DBSession = Depends(get_db)):
    session = Session()
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"id": str(session.id), "created_at": session.created_at.isoformat()}

# ---------- POST /sessions/{id}/messages (send a message -> LLM reply) ----------
@app.post("/sessions/{session_id}/messages", dependencies=[Depends(require_api_key)])
def send_message(session_id: uuid.UUID, body: dict, db: DBSession = Depends(get_db)):
    if not (session := db.get(Session, session_id)):
        raise HTTPException(404, "Session not found")
    user_text = body.get("content", "").strip()
    if not user_text:
        raise HTTPException(422, "'content' is required")

    # Persist user message
    user_msg = Message(session_id=session.id, role="user",
                       content=user_text, tokens=count_tokens(user_text))
    db.add(user_msg)
    db.commit()

    # Load FULL history from DB, then apply sliding window inside the LLM call
    history = db.execute(
        select(Message).where(Message.session_id == session.id)
        .order_by(Message.created_at)
    ).scalars().all()
    reply_text = chat_completion(history)

    reply = Message(session_id=session.id, role="assistant",
                    content=reply_text, tokens=count_tokens(reply_text))
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return {"reply": reply_text, "reply_id": str(reply.id)}

# ---------- GET /sessions/{id}/messages ----------
@app.get("/sessions/{session_id}/messages", dependencies=[Depends(require_api_key)])
def get_messages(session_id: uuid.UUID, db: DBSession = Depends(get_db)):
    if not db.get(Session, session_id):
        raise HTTPException(404, "Session not found")
    messages = db.execute(
        select(Message).where(Message.session_id == session_id)
        .order_by(Message.created_at)
    ).scalars().all()
    return [
        {"id": str(m.id), "role": m.role, "content": m.content,
         "tokens": m.tokens, "created_at": m.created_at.isoformat()}
        for m in messages
    ]

# ---------- DELETE /sessions/{id} ----------
@app.delete("/sessions/{session_id}", status_code=204, dependencies=[Depends(require_api_key)])
def delete_session(session_id: uuid.UUID, db: DBSession = Depends(get_db)):
    session = db.get(Session, session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    db.delete(session)  # CASCADE removes messages too
    db.commit()