from openai import OpenAI          # same SDK, different base_url
from app.config import settings
from app.models import Message

client = OpenAI(
    api_key=settings.groq_api_key,
    base_url="https://api.groq.com/openai/v1",
)

def count_tokens(text: str) -> int:
    return max(1, len(text) // 4)

def sliding_window(messages: list[Message], window: int) -> list[Message]:
    """Most recent `window` messages, ordered chronologically."""
    return sorted(messages[-window:], key=lambda m: m.created_at)

def chat_completion(history: list[Message], window: int | None = None) -> str:
    window = window or settings.sliding_window_size
    recent = sliding_window(history, window)
    response = client.chat.completions.create(
        model=settings.llm_model,   # "openai/gpt-oss-20b"
        messages=[{"role": m.role, "content": m.content} for m in recent],
    )
    return response.choices[0].message.content