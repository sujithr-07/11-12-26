import os

os.environ.setdefault("API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL",
    "postgresql+psycopg2://chat_user:chat_pass@localhost:5432/chat_test")
os.environ.setdefault("GROQ_API_KEY", "fake-key-for-tests")
os.environ.setdefault("RATE_LIMIT_MESSAGES", "5")