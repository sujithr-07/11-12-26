from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    api_key: str
    groq_api_key: str = ""
    llm_model: str = "openai/gpt-oss-20b"
    sliding_window_size: int = 20

    rate_limit_messages: int = 20
    rate_limit_window_minutes: int = 60
    input_cost_per_m: float = 0.10
    output_cost_per_m: float = 0.50

    class Config:
        env_file = ".env"

settings = Settings()

