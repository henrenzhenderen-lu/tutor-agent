"""从已持久化的 Chroma 检索，不重新建库。"""
from functools import lru_cache

from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.documents import Document

try:
    from langchain_chroma import Chroma
except ImportError:  # 兼容旧版
    from langchain_community.vectorstores import Chroma

from src.config import CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL


@lru_cache(maxsize=1)
def _load_vectorstore() -> Chroma:
    import os
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL)
    return Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=embeddings,
        collection_name=COLLECTION_NAME,
    )


def _ensure_metadata(docs: list[Document]) -> None:
    for i, doc in enumerate(docs):
        doc.metadata.setdefault("source", "unknown")
        doc.metadata.setdefault("chunk_id", f"chunk-{i:04d}")


def retrieve(query: str, k: int = 3) -> list[Document]:
    """返回 top-k Document，metadata 保证带 source 与 chunk_id。"""
    docs = _load_vectorstore().similarity_search(query, k=k)
    _ensure_metadata(docs)
    return docs


def retrieve_with_scores(query: str, k: int = 3) -> list[tuple[Document, float]]:
    """调试用：返回 (Document, 相似度分数)。"""
    results = _load_vectorstore().similarity_search_with_score(query, k=k)
    docs = [doc for doc, _ in results]
    _ensure_metadata(docs)
    return [(doc, score) for doc, score in results]
