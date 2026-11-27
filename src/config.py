"""读取 .env，集中暴露常量；LLM 配置缺失时明确退出。"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

CHROMA_DIR = os.getenv("CHROMA_DIR", "./chroma_db")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
COLLECTION_NAME = "physics_mechanics"
CORPUS_DIR = BASE_DIR / "corpus"

LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()

_MISSING = [
    name for name, value in (
        ("LLM_API_KEY", LLM_API_KEY),
        ("LLM_BASE_URL", LLM_BASE_URL),
        ("LLM_MODEL", LLM_MODEL),
    ) if not value
]
if _MISSING:
    print(
        "[CONFIG ERROR] 缺少 LLM 配置：" + ", ".join(_MISSING) + "。\n"
        "请在 tutor-agent/.env 中填写（key 只放 .env，切勿写进代码）：\n"
        "  LLM_API_KEY=你的密钥\n"
        "  LLM_BASE_URL=https://api.deepseek.com/v1  # 或其他兼容端点\n"
        "  LLM_MODEL=deepseek-chat",
        file=sys.stderr,
    )
    sys.exit(1)
