import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Load environment configuration
load_dotenv()

from rag import ingest_knowledge, get_chroma_client, COLLECTION_NAME, DEFAULT_KNOWLEDGE_DIR, DEFAULT_CHROMA_DIR

def main():
    print("=" * 60)
    print("SupportAI - Knowledge Base Ingestion")
    print("=" * 60)

    knowledge_path = os.getenv("KNOWLEDGE_DIR", str(DEFAULT_KNOWLEDGE_DIR))
    chroma_path = os.getenv("CHROMA_PERSIST_DIRECTORY", str(DEFAULT_CHROMA_DIR))
    embedding_provider = os.getenv("EMBEDDING_PROVIDER", "lightweight")

    print(f"Knowledge Directory : {knowledge_path}")
    print(f"ChromaDB Persistence: {chroma_path}")
    print(f"Embedding Provider  : {embedding_provider}")
    print("-" * 60)

    try:
        total_chunks = ingest_knowledge(
            knowledge_dir=Path(knowledge_path),
            persist_directory=chroma_path,
            embedding_provider=embedding_provider
        )
        print(f"\n[SUCCESS] Ingested {total_chunks} policy chunks into ChromaDB collection '{COLLECTION_NAME}'.")
        print(f"[STATUS] Local vector store is ready at '{chroma_path}'.")
        print("=" * 60)
    except Exception as e:
        print(f"\n[ERROR] Ingestion failed: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
