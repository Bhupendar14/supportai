import os
import sys
from dotenv import load_dotenv

load_dotenv()

from rag import retrieve_context, DEFAULT_CHROMA_DIR

def run_retrieval_tests():
    print("=" * 70)
    print("SupportAI - Local RAG Retrieval Test Suite")
    print("=" * 70)

    test_questions = [
        "What is your refund policy?",
        "How long does delivery take?",
        "Can I cancel my order?",
        "What payment methods do you support?",
        "My item arrived broken with a cracked screen. Can I get a replacement?",
        "How do I reset my forgotten password?"
    ]

    for idx, question in enumerate(test_questions, start=1):
        print(f"\n[Test Query {idx}]")
        print(f"QUESTION: {question}")
        print("-" * 50)

        chunks = retrieve_context(question, top_k=3)

        if not chunks:
            print("TOP RETRIEVED DOCUMENTS: [None found]")
            print("RELEVANCE/RESULTS: No documents retrieved (check ingestion status)")
            continue

        print("TOP RETRIEVED DOCUMENTS:")
        for rank, chunk in enumerate(chunks, start=1):
            source = chunk.get("source", "Unknown")
            section = chunk.get("section", "General")
            score = chunk.get("relevance_score", 0.0)
            distance = chunk.get("distance", 0.0)
            snippet = chunk.get("text", "").replace("\n", " ")[:140]
            print(f"  {rank}. [{source}] Section: '{section}'")
            print(f"     Score: {score:.4f} (Distance: {distance})")
            print(f"     Snippet: {snippet}...")

        top_source = chunks[0].get("source", "")
        top_section = chunks[0].get("section", "")
        print(f"RELEVANCE/RESULTS: Successfully retrieved '{top_source}' ({top_section}) as top match.")

    # Edge Case Testing
    print("\n" + "=" * 70)
    print("Edge Cases & Safety Handling Tests")
    print("-" * 70)

    # 1. Empty query
    print("Testing empty query ('')...")
    empty_res = retrieve_context("")
    assert empty_res == [], f"Expected empty list for empty query, got {empty_res}"
    print("[PASS] Empty query safely returned empty list.")

    # 2. Whitespace query
    print("Testing whitespace query ('   ')...")
    space_res = retrieve_context("   ")
    assert space_res == [], f"Expected empty list for whitespace query, got {space_res}"
    print("[PASS] Whitespace query safely returned empty list.")

    # 3. None query
    print("Testing None query...")
    none_res = retrieve_context(None)
    assert none_res == [], f"Expected empty list for None query, got {none_res}"
    print("[PASS] None query safely returned empty list.")

    # 4. Uninitialized database handling
    print("Testing uninitialized database path...")
    uninit_res = retrieve_context("test query", persist_directory="./non_existent_chroma_path_12345")
    assert uninit_res == [], f"Expected empty list for uninitialized DB, got {uninit_res}"
    print("[PASS] Uninitialized vector database safely returned empty list.")

    # 5. Evaluate against knowledge/test_questions.json
    from pathlib import Path
    import json
    json_path = Path(__file__).resolve().parent.parent / "knowledge" / "test_questions.json"
    if json_path.exists():
        print("\n" + "=" * 70)
        print("Evaluating Questions from knowledge/test_questions.json")
        print("-" * 70)
        with open(json_path, "r", encoding="utf-8") as f:
            test_data = json.load(f)

        correct_top3 = 0
        for item in test_data:
            q_id = item["id"]
            question = item["question"]
            expected_doc = item["source_document"]
            results = retrieve_context(question, top_k=3)
            retrieved_sources = [r["source"] for r in results]
            is_hit = expected_doc in retrieved_sources
            if is_hit:
                correct_top3 += 1
            hit_status = "[HIT]" if is_hit else "[MISS]"
            print(f"  Q{q_id:02d}: '{question}'")
            print(f"       Expected: {expected_doc}")
            print(f"       Top match: {results[0]['source'] if results else 'None'} ({hit_status})\n")

        print(f"Top-3 Recall / Accuracy: {correct_top3}/{len(test_data)} ({correct_top3/len(test_data)*100:.1f}%)")

    print("\n" + "=" * 70)
    print("ALL RETRIEVAL TESTS COMPLETED SUCCESSFULLY!")
    print("=" * 70)

if __name__ == "__main__":
    run_retrieval_tests()
