"""建库脚本：加载 corpus -> 分块 -> 写入 Chroma。"""
from langchain_community.document_loaders import DirectoryLoader, PyPDFLoader, TextLoader
from langchain_huggingface import HuggingFaceEmbeddings
try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except ImportError:  # 兼容旧版
    from langchain.text_splitter import RecursiveCharacterTextSplitter

try:
    from langchain_chroma import Chroma
except ImportError:  # 兼容旧版
    from langchain_community.vectorstores import Chroma

from src.config import CHROMA_DIR, COLLECTION_NAME, CORPUS_DIR, EMBEDDING_MODEL


def build_index() -> None:
    docs = []
    docs += DirectoryLoader(
        str(CORPUS_DIR), glob="**/*.txt", loader_cls=TextLoader,
        loader_kwargs={"encoding": "utf-8"}, show_progress=False,
    ).load()
    docs += DirectoryLoader(
        str(CORPUS_DIR), glob="**/*.pdf", loader_cls=PyPDFLoader, show_progress=False,
    ).load()

    # chunk_size 保持 500（bge-small-zh 的 max_seq_length 是 512 token，再大会截断）；
    # 12 份讲义共约 2.57 万字，overlap 由 80 调到 20，使 chunk 总数落在 40~60 的目标区间。
    splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=20)
    chunks = splitter.split_documents(docs)
    for i, chunk in enumerate(chunks):
        chunk.metadata["chunk_id"] = f"chunk-{i:04d}"

    import os
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL)
    vectorstore = Chroma.from_documents(
        documents=chunks,
        embedding=embeddings,
        persist_directory=CHROMA_DIR,
        collection_name=COLLECTION_NAME,
    )

    print(f"文档数: {len(docs)}")
    print(f"chunk 数: {len(chunks)}")
    print(f"collection 中向量条数: {len(vectorstore.get()['ids'])}")


if __name__ == "__main__":
    build_index()
