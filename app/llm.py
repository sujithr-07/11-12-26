from openai import OpenAI, APIError
from tenacity import retry, retry_if_exception_type, wait_exponential, stop_after_attempt
from app.config import settings
from app.models import Message

client = OpenAI(
    api_key=settings.groq_api_key,
    base_url="https://api.groq.com/openai/v1",
)

class LLMUnavailableError(Exception):
    """Raised after all retries fail."""

def count_tokens(text: str) -> int:
    return max(1, len(text) // 4)

def sliding_window(messages: list[Message], window: int) -> list[Message]:
    return sorted(messages[-window:], key=lambda m: m.created_at)

def _build_payload(history: list[Message], window: int):
    recent = sliding_window(history, window)
    return [{"role": m.role, "content": m.content} for m in recent]

@retry(
    retry=retry_if_exception_type(APIError),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    stop=stop_after_attempt(3),
    reraise=True,
)
def _stream_api(payload):
    return client.chat.completions.create(
        model=settings.llm_model,
        messages=payload,
        stream=True,
    )

def stream_chat_completion(history: list[Message], window: int | None = None):
    """Yields text chunks, then a final dict with usage. Raises LLMUnavailableError."""
    window = window or settings.sliding_window_size
    payload = _build_payload(history, window)
    try:
        stream = _stream_api(payload)
    except APIError as e:
        raise LLMUnavailableError(str(e)) from e

    usage = {"input_tokens": 0, "output_tokens": 0}
    try:
        for chunk in stream:
            # last chunk may carry usage stats
            if getattr(chunk, "usage", None):
                usage["input_tokens"] = chunk.usage.prompt_tokens
                usage["output_tokens"] = chunk.usage.completion_tokens
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
    except APIError as e:
        raise LLMUnavailableError(str(e)) from e
    yield {"__usage__": usage}

@retry(
    retry=retry_if_exception_type(APIError),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    stop=stop_after_attempt(3),
    reraise=True,
)
def chat_completion(history: list[Message], window: int | None = None) -> str:
    window = window or settings.sliding_window_size
    response = client.chat.completions.create(
        model=settings.llm_model,
        messages=_build_payload(history, window),
    )
    return response.choices[0].message.content