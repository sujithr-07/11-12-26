import uuid
from datetime import datetime
from sqlalchemy import (Column, String, Text, Integer, DateTime,
                        ForeignKey, Numeric, func)
from sqlalchemy.dialects.postgresql import UUID
from app.database import Base

class Session(Base):
    __tablename__ = "sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    api_key = Column(String(255), nullable=False, default="anon")   # NEW: tracks who owns the session

class Message(Base):
    __tablename__ = "messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    tokens = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

# NEW: token/cost tracking per session
class SessionUsage(Base):
    __tablename__ = "session_usage"

    session_id = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"),
                        primary_key=True)
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    input_cost = Column(Numeric(10, 6), nullable=False, default=0)
    output_cost = Column(Numeric(10, 6), nullable=False, default=0)
    request_count = Column(Integer, nullable=False, default=0)