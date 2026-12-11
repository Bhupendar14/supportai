import os
import re
import math
import hashlib
from pathlib import Path
from typing import List, Dict, Any, Optional

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

# Base Paths
BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_KNOWLEDGE_DIR = BACKEND_DIR.parent / "knowledge"
DEFAULT_CHROMA_DIR = BACKEND_DIR / "chroma_db"
COLLECTION_NAME = "support_knowledge"

STOPWORDS = {
    "a", "about", "after", "all", "also", "an", "and", "any", "are", "as", "at",
    "be", "because", "been", "before", "being", "between", "both", "but", "by",
    "can", "could", "did", "do", "does", "doing", "down", "during", "each",
    "few", "for", "from", "further", "had", "has", "have", "having", "he", "her",
    "here", "hers", "herself", "him", "himself", "his", "how", "i", "if", "in",
    "into", "is", "it", "its", "itself", "just", "me", "more", "most", "my",
    "myself", "no", "nor", "not", "now", "of", "off", "on", "once", "only", "or",
    "other", "our", "ours", "ourselves", "out", "over", "own", "s", "same", "she",
    "should", "so", "some", "such", "than", "that", "the", "their", "theirs",
    "them", "themselves", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "until", "up", "very", "was", "we", "were",
    "what", "when", "where", "which", "while", "who", "whom", "why", "will",
    "with", "would", "you", "your", "yours", "yourself", "yourselves"
}

# Domain-specific synonym mappings to enhance lexical match quality
SYNONYMS = {
    "cracked": "damaged defective",
    "broken": "damaged defective",
    "damaged": "damaged defective component",
    "return": "refund return eligibility window",
    "refund": "refund return eligibility window",
    "shipping": "delivery ground transit shipment",
    "delivery": "delivery ground transit shipment",
    "deliver": "delivery shipment arrive",
    "cancel": "cancellation cancel window orders",
    "cancellation": "cancellation cancel window orders",
    "payment": "payment billing card checkout charge",
    "charged": "charge payment billing transaction debit",
    "password": "password reset login account lockout",
    "unlock": "lockout locked account reset"
}


class LightweightHashEmbeddingFunction(EmbeddingFunction[Documents]):
    """
    Fast, deterministic offline embedding function for local testing & development.
    Produces 256-dimensional normalized term frequency vectors with stopword filtering
    and customer support keyword expansion.
    """
    def __init__(self, dim: int = 256):
        self.dim = dim

    def __call__(self, input: Documents) -> Embeddings:
        embeddings: Embeddings = []
        for text in input:
            vec = [0.0] * self.dim
            raw_tokens = re.findall(r"\b[a-zA-Z0-9_\-]{2,}\b", text.lower())

            expanded_tokens = []
            for t in raw_tokens:
                if t in STOPWORDS:
                    continue
                expanded_tokens.append(t)
                if t in SYNONYMS:
                    expanded_tokens.extend(SYNONYMS[t].split())

            if not expanded_tokens:
                embeddings.append(vec)
                continue

            for token in expanded_tokens:
                # Hash token to dimension bucket
                bucket = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % self.dim
                vec[bucket] += 1.0

            # L2 normalize
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [round(v / norm, 6) for v in vec]
            embeddings.append(vec)

        return embeddings


def get_embedding_function(provider: Optional[str] = None) -> Any:
    """
    Returns the configured embedding provider function.
    Supported: 'lightweight' (default), 'chroma_default', 'gemini'
    """
    if provider is None:
        provider = os.getenv("EMBEDDING_PROVIDER", "lightweight").lower()

    if provider == "gemini":
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY environment variable is required for 'gemini' embedding provider.")
        try:
            import chromadb.utils.embedding_functions as ef
            return ef.GoogleGenerativeAiEmbeddingFunction(api_key=api_key)
        except Exception as e:
            raise RuntimeError(f"Failed to initialize Gemini embedding provider: {e}")

    elif provider == "chroma_default":
        try:
            import chromadb.utils.embedding_functions as ef
            return ef.DefaultEmbeddingFunction()
        except Exception:
            return LightweightHashEmbeddingFunction()

    else:
        # Default: fast, deterministic local embedding function
        return LightweightHashEmbeddingFunction()


def get_chroma_client(persist_directory: Optional[str] = None) -> chromadb.PersistentClient:
    """
    Initializes and returns a persistent ChromaDB client.
    """
    persist_path = persist_directory or os.getenv("CHROMA_PERSIST_DIRECTORY", str(DEFAULT_CHROMA_DIR))
    os.makedirs(persist_path, exist_ok=True)
    return chromadb.PersistentClient(path=persist_path)


def load_documents(knowledge_dir: Optional[Path] = None) -> List[Dict[str, str]]:
    """
    Loads all .txt policy documents from the knowledge directory.
    Excludes test/metadata files.
    """
    k_dir = Path(knowledge_dir) if knowledge_dir else DEFAULT_KNOWLEDGE_DIR
    if not k_dir.exists():
        raise FileNotFoundError(f"Knowledge directory not found: {k_dir}")

    documents = []
    for filepath in sorted(k_dir.glob("*.txt")):
        filename = filepath.name
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read().strip()
        if content:
            documents.append({
                "source": filename,
                "filepath": str(filepath),
                "content": content
            })

    return documents


def split_into_chunks(documents: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """
    Splits policy documents into cohesive section chunks.
    Preserves document title and section headings for grounded retrieval.
    """
    chunks = []
    chunk_counter = 0

    for doc in documents:
        source = doc.get("source") or doc.get("filename", "document.txt")
        content = doc.get("content") or doc.get("text", "")

        # Extract main document title if present
        title_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
        doc_title = title_match.group(1).strip() if title_match else source

        # Split by markdown section headers (## )
        sections = re.split(r"(?m)^(?=##\s+)", content)

        for section in sections:
            section_clean = section.strip()
            if not section_clean or section_clean.startswith("# "):
                continue

            # Extract section heading
            heading_match = re.match(r"^##\s+(.+)$", section_clean, re.MULTILINE)
            section_heading = heading_match.group(1).strip() if heading_match else "General"

            # Clean body
            chunk_text = f"Document: {doc_title} ({source})\nSection: {section_heading}\n\n{section_clean}"

            chunk_id = f"{Path(source).stem}_{chunk_counter}"
            chunk_counter += 1

            chunks.append({
                "id": chunk_id,
                "text": chunk_text,
                "metadata": {
                    "source": source,
                    "section": section_heading,
                    "doc_title": doc_title,
                    "chunk_id": chunk_id
                }
            })

    return chunks


def ingest_knowledge(
    knowledge_dir: Optional[Path] = None,
    persist_directory: Optional[str] = None,
    embedding_provider: Optional[str] = None
) -> int:
    """
    Ingests all policy documents into ChromaDB.
    Re-creates the collection to ensure an up-to-date index.
    """
    client = get_chroma_client(persist_directory)
    embedding_fn = get_embedding_function(embedding_provider)

    try:
        client.delete_collection(name=COLLECTION_NAME)
    except Exception:
        pass

    collection = client.create_collection(
        name=COLLECTION_NAME,
        embedding_function=embedding_fn,
        metadata={"hnsw:space": "cosine"}
    )

    documents = load_documents(knowledge_dir)
    chunks = split_into_chunks(documents)

    if not chunks:
        return 0

    ids = [c["id"] for c in chunks]
    texts = [c["text"] for c in chunks]
    metadatas = [c["metadata"] for c in chunks]

    collection.add(
        ids=ids,
        documents=texts,
        metadatas=metadatas
    )

    return len(chunks)


def retrieve_context(
    query: str,
    top_k: int = 3,
    persist_directory: Optional[str] = None,
    embedding_provider: Optional[str] = None,
    source_filter: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Retrieves the top_k most relevant document chunks for a customer query.
    Supports optional category/source filtering with automatic fallback.
    Safely handles empty queries and uninitialized vector databases.
    """
    # 1. Validate query safely
    if not query or not isinstance(query, str) or not query.strip():
        return []

    clean_query = query.strip()

    # 2. Check client and collection existence safely
    try:
        client = get_chroma_client(persist_directory)
        embedding_fn = get_embedding_function(embedding_provider)
        collection = client.get_collection(
            name=COLLECTION_NAME,
            embedding_function=embedding_fn
        )
    except Exception:
        # Collection does not exist or database is uninitialized
        return []

    count = collection.count()
    if count == 0:
        return []

    # 3. Perform similarity search
    actual_k = min(top_k, count)
    where_filter = {"source": source_filter} if source_filter else None

    query_params = {
        "query_texts": [clean_query],
        "n_results": actual_k,
        "include": ["documents", "metadatas", "distances"]
    }
    if where_filter:
        query_params["where"] = where_filter

    results = collection.query(**query_params)

    # Fallback to unfiltered query if filtered query returned no results
    if where_filter and (not results or not results.get("documents") or not results["documents"][0]):
        query_params.pop("where", None)
        results = collection.query(**query_params)

    retrieved_items = []
    if results and "documents" in results and results["documents"]:
        docs = results["documents"][0]
        metas = results["metadatas"][0] if "metadatas" in results else [{}] * len(docs)
        distances = results["distances"][0] if "distances" in results else [0.0] * len(docs)

        for doc_text, meta, dist in zip(docs, metas, distances):
            sim_score = round(max(0.0, 1.0 - dist), 4) if dist is not None else 1.0
            retrieved_items.append({
                "text": doc_text,
                "source": meta.get("source", "unknown"),
                "section": meta.get("section", ""),
                "doc_title": meta.get("doc_title", ""),
                "distance": round(dist, 4) if dist is not None else None,
                "relevance_score": sim_score
            })

    return retrieved_items
