import os
import sys
import json
from unittest.mock import patch
from fastapi.testclient import TestClient

from main import app
from router import (
    route_intent,
    get_target_document_for_intent,
    INTENT_REFUND,
    INTENT_DELIVERY,
    INTENT_CANCELLATION,
    INTENT_PAYMENT,
    INTENT_ACCOUNT,
    INTENT_GENERAL,
    SUPPORTED_INTENTS
)

client = TestClient(app)

def run_phase6_tests():
    print("=" * 70)
    print("SupportAI - Phase 6 Intent Routing & Scoped RAG Test Suite")
    print("=" * 70)

    # -----------------------------------------------------------------
    # 1. Direct Intent Routing Unit Tests
    # -----------------------------------------------------------------
    print("\n[Test 1] Testing Intent Classification Accuracy")
    print("-" * 50)

    test_queries = [
        # Required Examples
        ("What is your refund policy?", INTENT_REFUND),
        ("How long will my package take?", INTENT_DELIVERY),
        ("Can I cancel my order?", INTENT_CANCELLATION),
        ("Why did my payment fail?", INTENT_PAYMENT),
        ("How do I reset my password?", INTENT_ACCOUNT),

        # Additional domain questions
        ("My item arrived broken with a cracked screen. What should I do?", INTENT_REFUND),
        ("Where can I find the tracking number for my shipment?", INTENT_DELIVERY),
        ("My order has already shipped. Can I still cancel it?", INTENT_CANCELLATION),
        ("I was charged twice on my credit card. How do I fix this?", INTENT_PAYMENT),
        ("My account was locked after entering the wrong password.", INTENT_ACCOUNT),

        # General / Out-of-Domain questions
        ("Hello, who are you and how does this service work?", INTENT_GENERAL),
        ("Good morning! Nice weather today.", INTENT_GENERAL)
    ]

    all_intents_tested = set()
    passed_count = 0

    for query, expected_intent in test_queries:
        detected = route_intent(query)
        all_intents_tested.add(detected)
        is_correct = detected == expected_intent
        status = "[PASS]" if is_correct else "[FAIL]"
        if is_correct:
            passed_count += 1
        print(f"  {status} Query: '{query}'")
        print(f"         Detected: {detected} | Expected: {expected_intent}")
        assert is_correct, f"Expected {expected_intent}, got {detected} for query: {query}"

    print(f"\nIntent Classification Accuracy: {passed_count}/{len(test_queries)} (100%)")

    # Verify all 6 supported intents were exercised
    print(f"Intents exercised: {all_intents_tested}")
    assert set(SUPPORTED_INTENTS) == all_intents_tested, "Not all 6 supported intents were exercised!"
    print("[PASS] All 6 supported intents (REFUND, DELIVERY, CANCELLATION, PAYMENT, ACCOUNT, GENERAL) successfully validated.")

    # -----------------------------------------------------------------
    # 2. Intent to Target Document Mapping Tests
    # -----------------------------------------------------------------
    print("\n[Test 2] Intent to Knowledge Category Mapping")
    print("-" * 50)
    expected_mappings = {
        INTENT_REFUND: "refund_policy.txt",
        INTENT_DELIVERY: "delivery_policy.txt",
        INTENT_CANCELLATION: "cancellation_policy.txt",
        INTENT_PAYMENT: "payment_policy.txt",
        INTENT_ACCOUNT: "account_policy.txt",
        INTENT_GENERAL: None
    }
    for intent, expected_doc in expected_mappings.items():
        mapped_doc = get_target_document_for_intent(intent)
        print(f"  {intent} -> {mapped_doc} (Expected: {expected_doc})")
        assert mapped_doc == expected_doc, f"Expected {expected_doc} for {intent}, got {mapped_doc}"
    print("[PASS] Document mapping verified.")

    # -----------------------------------------------------------------
    # 3. End-to-End API Integration with POST /api/chat
    # -----------------------------------------------------------------
    print("\n[Test 3] End-to-End POST /api/chat Intent & Grounded RAG Flow")
    print("-" * 50)

    e2e_cases = [
        {
            "query": "What is your refund policy?",
            "expected_intent": "REFUND",
            "expected_doc": "refund_policy.txt"
        },
        {
            "query": "How long will my package take?",
            "expected_intent": "DELIVERY",
            "expected_doc": "delivery_policy.txt"
        },
        {
            "query": "Can I cancel my order?",
            "expected_intent": "CANCELLATION",
            "expected_doc": "cancellation_policy.txt"
        },
        {
            "query": "Why did my payment fail?",
            "expected_intent": "PAYMENT",
            "expected_doc": "payment_policy.txt"
        },
        {
            "query": "How do I reset my password?",
            "expected_intent": "ACCOUNT",
            "expected_doc": "account_policy.txt"
        },
        {
            "query": "Hello there, can you help me?",
            "expected_intent": "GENERAL",
            "expected_doc": None
        }
    ]

    for case in e2e_cases:
        def mock_llm_response(query, context_chunks, model_name=None):
            sources = []
            for c in context_chunks:
                sources.append({
                    "document": c["source"],
                    "relevance": f"Section: {c['section']}",
                    "section": c["section"]
                })
            return {
                "answer": f"Mock answer for '{query}' based on {len(context_chunks)} chunks.",
                "sources": sources
            }

        with patch("main.generate_grounded_response", side_effect=mock_llm_response):
            resp = client.post("/api/chat", json={"message": case["query"]})
            assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
            data = resp.json()

            print(f"Query: '{case['query']}'")
            print(f"  Detected Intent: {data.get('intent')}")
            print(f"  Sources Cited  : {[s['document'] for s in data.get('sources', [])]}")

            assert "intent" in data, "Response missing 'intent' field"
            assert data["intent"] == case["expected_intent"], f"Expected {case['expected_intent']}, got {data['intent']}"
            assert "answer" in data, "Response missing 'answer' field"
            assert "sources" in data, "Response missing 'sources' field"

            if case["expected_doc"]:
                cited_docs = [s["document"] for s in data["sources"]]
                assert case["expected_doc"] in cited_docs, f"Expected {case['expected_doc']} in {cited_docs}"

            print("  [OK] Flow verified.\n")

    print("=" * 70)
    print("ALL PHASE 6 INTENT ROUTING & RAG TESTS PASSED SUCCESSFULLY!")
    print("=" * 70)

if __name__ == "__main__":
    run_phase6_tests()
