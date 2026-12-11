from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    api_key: str
    groq_api_key: str = ""
    llm_model: str = "openai/gpt-oss-20b"
    sliding_window_size: int = 20

    class Config:
        env_file = ".env"

settings = Settings()