import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).parent
ENV_PATH = ROOT / ".env"
load_dotenv(ENV_PATH)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
IMAGE_MODEL = os.getenv("IMAGE_MODEL") or "openai/gpt-5.4-image-2"
TEXT_MODEL = os.getenv("TEXT_MODEL") or "openai/gpt-5.6-terra"


def api_key() -> str:
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def save_api_key(key: str) -> None:
    """Write/replace OPENROUTER_API_KEY in .env."""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    lines = [l for l in lines if not l.startswith("OPENROUTER_API_KEY=")]
    lines.insert(0, f"OPENROUTER_API_KEY={key.strip()}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["OPENROUTER_API_KEY"] = key.strip()
