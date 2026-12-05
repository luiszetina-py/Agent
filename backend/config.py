from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DB_PATH = BASE_DIR / "procedural_memory.db"
SANDBOX_ROOT = BASE_DIR / "sandbox_runs"
FIXTURES_DIR = BASE_DIR / "fixtures" / "generated"
UPLOADS_DIR = BASE_DIR / "sandbox_runs" / "_uploads"

GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
GROQ_REASONING_MODEL: str = os.getenv("GROQ_REASONING_MODEL", "openai/gpt-oss-120b")
GROQ_VISION_MODEL: str = os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")
GROQ_AUDIO_MODEL: str = os.getenv("GROQ_AUDIO_MODEL", "whisper-large-v3-turbo")

SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)
FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
