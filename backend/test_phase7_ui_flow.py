import os
import sys
import json
from unittest.mock import patch
from fastapi.testclient import TestClient

from main import app
from router import route_intent
import llm

client = TestClient(app)

EXAMPLE_QUESTIONS = [
    ("What is your refund policy?", "REFUND", "refund_policy.txt"),
    ("How long does delivery take?", "DELIVERY", "delivery_policy.txt"),
    ("Can I cancel my order?", "CANCELLATION", "cancellation_policy.txt"),
    ("What payment methods do you support?", "PAYMENT", "payment_policy.txt")
]

MANUAL_QUESTIONS = [
    ("I received a cracked screen, how do I get a replacement?", "REFUND", "refund_policy.txt"),
    ("How do I reset my forgotten password?", "ACCOUNT", "account_policy.txt")
]

def run_phase7_verification():
    print("=" * 70)
    print("SupportAI - Phase 7 UI Integration & End-to-End Verification")
    print("=" * 70)

    # 1. Test 4 Clickable Example Questions
    print("\n[Step 1] Testing 4 Required Clickable Example Questions")
    print("-" * 50)

    for idx, (question, exp_intent, exp_doc) in enumerate(EXAMPLE_QUESTIONS, start=1):
        def mock_llm_response(query, context_chunks, model_name=None):
            return {
                "answer": f"NovaMart official policy response for '{query}'. Grounded in {len(context_chunks)} chunks.",
                "sources": [{"document": c["source"], "relevance": f"Section: {c['section']}", "section": c["section"]} for c in context_chunks]
            }

        with patch("main.generate_grounded_response", side_effect=mock_llm_response):
            resp = client.post("/api/chat", json={"message": question})
            assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"
            data = resp.json()

            print(f"Example {idx}: '{question}'")
            print(f"  -> Intent: {data['intent']} (Expected: {exp_intent})")
            print(f"  -> Answer: {data['answer'][:80]}...")
            print(f"  -> Sources: {[s['document'] for s in data['sources']]}")

            assert data["intent"] == exp_intent, f"Intent mismatch: {data['intent']} vs {exp_intent}"
            assert exp_doc in [s["document"] for s in data["sources"]], f"Source missing: {exp_doc}"
            print("  [PASS] Verified.\n")

    # 2. Test Manual Questions
    print("\n[Step 2] Testing Manual Customer Questions")
    print("-" * 50)

    for idx, (question, exp_intent, exp_doc) in enumerate(MANUAL_QUESTIONS, start=1):
        def mock_llm_response(query, context_chunks, model_name=None):
            return {
                "answer": f"Grounded response for manual question: '{query}'.",
                "sources": [{"document": c["source"], "relevance": f"Section: {c['section']}", "section": c["section"]} for c in context_chunks]
            }

        with patch("main.generate_grounded_response", side_effect=mock_llm_response):
            resp = client.post("/api/chat", json={"message": question})
            assert resp.status_code == 200
            data = resp.json()

            print(f"Manual {idx}: '{question}'")
            print(f"  -> Intent: {data['intent']} (Expected: {exp_intent})")
            print(f"  -> Sources: {[s['document'] for s in data['sources']]}")
            assert data["intent"] == exp_intent
            assert exp_doc in [s["document"] for s in data["sources"]]
            print("  [PASS] Verified.\n")

    # 3. Test Backend Failure State (e.g. 503 error)
    print("\n[Step 3] Testing Backend Failure State (HTTP 503)")
    print("-" * 50)

    with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=True):
        resp = client.post("/api/chat", json={"message": "What is your refund policy?"})
        print(f"Status Code: {resp.status_code}")
        print(f"Error Detail: {resp.json().get('detail')}")
        assert resp.status_code == 503
        assert "GEMINI_API_KEY is not configured" in resp.json().get("detail", "")
        print("[PASS] Backend failure state returned HTTP 503 correctly for UI error display.\n")

    print("=" * 70)
    print("ALL PHASE 7 UI & BACKEND FLOW TESTS PASSED!")
    print("=" * 70)

if __name__ == "__main__":
    run_phase7_verification()
