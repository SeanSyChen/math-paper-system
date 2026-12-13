"""系统配置读取（支持 .env）。"""

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv(*_a, **_kw):
        return False

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
EXPORT_DIR = DATA_DIR / "exports"
EXPORT_DIR.mkdir(exist_ok=True)

DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "paper.db")))
if not DB_PATH.is_absolute():
    DB_PATH = ROOT / DB_PATH

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "mock").strip().lower()

ARK_API_KEY = os.getenv("ARK_API_KEY", "").strip()
ARK_BASE_URL = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").strip()
ARK_MODEL = os.getenv("ARK_MODEL", "doubao-seed-1-6-250615").strip()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8000"))
API_BASE = os.getenv("API_BASE", f"http://{API_HOST}:{API_PORT}")


def provider_ready(provider: str | None = None) -> bool:
    """判断某个 provider 是否具备真实调用大模型的条件。"""
    p = (provider or LLM_PROVIDER).lower()
    if p == "mock":
        return True
    if p == "doubao":
        return bool(ARK_API_KEY)
    if p == "openai":
        return bool(OPENAI_API_KEY)
    return False
