import os
import sys
import uuid
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import auth
import db
import router
import rag
import hitl
import llm
from main import app

client = TestClient(app)


# --------------------------------------------------------------------------
# 1. Auth Module Unit Tests
# --------------------------------------------------------------------------

def test_password_hashing_and_verification():
    hashed = auth.hash_password("MySecret@2026")
    assert "$" in hashed
    assert auth.verify_password("MySecret@2026", hashed) is True
    assert auth.verify_password("WrongPassword", hashed) is False
    assert auth.verify_password("anything", "malformed_hash_without_dollar") is False


def test_jwt_create_decode_and_tamper():
    user = {"id": "u1", "email": "u1@test.com", "name": "User One", "role": "customer"}
    token = auth.create_access_token(user, ttl_seconds=60)
    claims = auth.decode_access_token(token)
    assert claims["sub"] == "u1"
    assert claims["role"] == "customer"

    # Tampered signature must raise 401
    parts = token.split(".")
    bad_token = f"{parts[0]}.{parts[1]}.tamperedsig"
    with pytest.raises(Exception) as exc:
        auth.decode_access_token(bad_token)
    assert exc.value.status_code == 401

    # Expired token must raise 401
    expired = auth.create_access_token(user, ttl_seconds=-10)
    with pytest.raises(Exception) as exc2:
        auth.decode_access_token(expired)
    assert exc2.value.status_code == 401


# --------------------------------------------------------------------------
# 2. Intent Router Unit Tests
# --------------------------------------------------------------------------

@pytest.mark.parametrize("query,expected", [
    ("What is your refund policy?", "REFUND"),
    ("My product is damaged and cracked", "REFUND"),
    ("How long does shipping take?", "DELIVERY"),
    ("Where is my tracking number?", "DELIVERY"),
    ("I want to cancel my order", "CANCELLATION"),
    ("Why did my credit card payment fail?", "PAYMENT"),
    ("I saw a duplicate charge", "PAYMENT"),
    ("How do I reset my password?", "ACCOUNT"),
    ("My account is locked", "ACCOUNT"),
    ("", "GENERAL"),
    ("   ", "GENERAL"),
    ("Tell me a joke about space", "GENERAL"),
])
def test_intent_router_all_categories(query, expected):
    assert router.route_intent(query) == expected


# --------------------------------------------------------------------------
# 3. RAG Safety & Retrieval Unit Tests
# --------------------------------------------------------------------------

def test_rag_empty_and_uninitialized_safety(tmp_path):
    assert rag.retrieve_context("") == []
    assert rag.retrieve_context("   ") == []
    assert rag.retrieve_context(None) == []
    assert rag.retrieve_context("refund", persist_directory=str(tmp_path / "empty_chroma")) == []


def test_rag_retrieves_grounded_chunks():
    chunks = rag.retrieve_context("30 calendar days return window", top_k=3, source_filter="refund_policy.txt")
    assert len(chunks) > 0
    assert all(c["source"] == "refund_policy.txt" for c in chunks)
    assert all("relevance_score" in c and "section" in c for c in chunks)


# --------------------------------------------------------------------------
# 4. HITL Confidence & Sentiment Unit Tests
# --------------------------------------------------------------------------

def test_hitl_sentiment_and_escalation():
    sent, is_req = hitl.analyze_sentiment_and_intent("This is a scam! I want a lawyer!")
    assert sent == "frustrated"
    assert is_req is False

    sent2, is_req2 = hitl.analyze_sentiment_and_intent("Please connect me to a human representative")
    assert sent2 == "urgent"
    assert is_req2 is True

    low_conf = hitl.calculate_confidence(
        "This is unacceptable, connect me to a manager!",
        "GENERAL",
        [{"relevance_score": 0.15}],
        "I am sorry, the knowledge base does not contain that."
    )
    assert 0.05 <= low_conf < 0.52
    esc = hitl.evaluate_escalation("connect me to a manager", "GENERAL", [], "I am sorry", low_conf)
    assert esc["needs_escalation"] is True
    assert esc["priority"] == "urgent"

    high_conf = hitl.calculate_confidence(
        "What is your refund window?",
        "REFUND",
        [{"relevance_score": 0.65}],
        "Customers may request a return within 30 calendar days."
    )
    assert high_conf >= 0.70


def test_hitl_invalid_ticket_raises():
    with pytest.raises(ValueError):
        hitl.handle_agent_reply("NON-EXISTENT-999", "Alex", "Reply")


# --------------------------------------------------------------------------
# 5. LLM Guardrail & Fallback Unit Tests
# --------------------------------------------------------------------------

def test_llm_rejects_non_aiza_key_when_demo_false(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.InvalidSessionToken")
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("ALLOW_LOCAL_FALLBACK", "false")
    with pytest.raises(llm.GeminiNotConfiguredError):
        llm.generate_grounded_response("refund?", [{"source": "refund_policy.txt", "text": "30 days"}])


def test_llm_offline_similarity_refusal(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "chroma_default")
    res = llm._generate_offline_grounded_response(
        "Random question",
        [{"source": "refund_policy.txt", "section": "1. Overview", "text": "Refunds", "relevance_score": 0.12}]
    )
    assert "does not contain verified policy information" in res["answer"].lower()
    assert res["sources"] == []


# --------------------------------------------------------------------------
# 6. Full HTTP API + RBAC + Edge Case Integration Tests
# --------------------------------------------------------------------------

def test_api_auth_failures_and_registration():
    # Bad login credentials
    bad = client.post("/api/auth/login", json={"email": "customer@novamart.demo", "password": "wrong"})
    assert bad.status_code == 401

    # Short password registration -> 422
    short_pw = client.post("/api/auth/register", json={"email": "a@b.com", "name": "Ab", "password": "123"})
    assert short_pw.status_code == 422

    # Duplicate email registration -> 409
    dup = client.post("/api/auth/register", json={
        "email": "customer@novamart.demo",
        "name": "Dup User",
        "password": "ValidPassword123"
    })
    assert dup.status_code == 409


def test_api_full_rbac_and_workflow():
    # Health
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["auth_enabled"] is True

    # Customer token
    cust_tok = client.post("/api/auth/login", json={
        "email": "customer@novamart.demo",
        "password": "Customer@123"
    }).json()["access_token"]
    c_hdr = {"Authorization": f"Bearer {cust_tok}"}

    # Me endpoint
    me = client.get("/api/auth/me", headers=c_hdr)
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "customer"

    # Empty message -> 400
    assert client.post("/api/chat", headers=c_hdr, json={"message": "   "}).status_code == 400

    # Staff endpoints forbidden for customer -> 403
    assert client.get("/api/agent/tickets", headers=c_hdr).status_code == 403
    assert client.get("/api/admin/analytics", headers=c_hdr).status_code == 403
    assert client.get("/api/admin/knowledge", headers=c_hdr).status_code == 403
    assert client.post("/api/admin/knowledge/upload", headers=c_hdr, json={"title": "x", "content": "y"}).status_code == 403

    # Manual escalation + negative feedback escalation
    sess = f"unit_sess_{uuid.uuid4().hex[:6]}"
    chat_res = client.post("/api/chat", headers=c_hdr, json={"message": "How do I reset password?", "session_id": sess})
    assert chat_res.status_code == 200
    msg_id = chat_res.json()["message_id"]

    esc_res = client.post("/api/chat/escalate", headers=c_hdr, json={"session_id": sess})
    assert esc_res.status_code == 200
    t_id = esc_res.json()["ticket_id"]

    fb_neg = client.post("/api/feedback", headers=c_hdr, json={
        "message_id": msg_id,
        "session_id": sess,
        "rating": -1,
        "comment": "Need more help",
        "escalate_to_human": True
    })
    assert fb_neg.status_code == 200
    assert fb_neg.json()["status"] == "recorded_and_escalated"

    # Staff login
    agent_tok = client.post("/api/auth/login", json={
        "email": "agent@novamart.demo",
        "password": "Specialist@123"
    }).json()["access_token"]
    a_hdr = {"Authorization": f"Bearer {agent_tok}"}

    assert client.get("/api/agent/tickets/INVALID_ID", headers=a_hdr).status_code == 404
    details = client.get(f"/api/agent/tickets/{t_id}", headers=a_hdr)
    assert details.status_code == 200
    assert len(details.json()["conversation"]) >= 2

    # Empty knowledge upload -> 400
    assert client.post("/api/admin/knowledge/upload", headers=a_hdr, json={"title": "", "content": ""}).status_code == 400
    assert client.get("/api/admin/knowledge", headers=a_hdr).status_code == 200


def test_dynamic_ingest_blocks_path_traversal(tmp_path, monkeypatch):
    import dynamic_ingest
    monkeypatch.setattr(dynamic_ingest, "KNOWLEDGE_DIR", tmp_path)
    res = dynamic_ingest.ingest_custom_document("../../escape_test", "## Safe\nOnly inside knowledge dir.")
    assert res["status"] == "success"
    assert res["title"] == "escape_test.txt"
    assert (tmp_path / "escape_test.txt").exists()
    assert not (tmp_path.parent.parent / "escape_test.txt").exists()


def test_vercel_cors_preflight_allowed():
    for origin in ("https://customersupport-delta-two.vercel.app", "https://suport-ai-demo.vercel.app"):
        res = client.options(
            "/api/auth/login",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == origin
