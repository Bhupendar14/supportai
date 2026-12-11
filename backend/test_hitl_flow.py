import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_hitl_and_auth_complete_flow():
    print("=" * 70)
    print("SupportAI - Auth, RBAC, HITL & Honest Evals Verification Suite")
    print("=" * 70)

    # 1. Health check
    res = client.get("/health")
    assert res.status_code == 200
    health = res.json()
    assert health["hitl_enabled"] is True
    assert health["auth_enabled"] is True
    print(f"[PASS] Health verified (auth_enabled=True, embedding={health['embedding_provider']})")

    # 2. Unauthenticated access must be rejected (401)
    assert client.post("/api/chat", json={"message": "Hello"}).status_code == 401
    assert client.get("/api/agent/tickets").status_code == 401
    assert client.get("/api/admin/analytics").status_code == 401
    print("[PASS] Unauthenticated requests rejected with HTTP 401.")

    # 3. Customer login + RBAC check (customer cannot access /api/agent/* or /api/admin/*)
    cust_login = client.post("/api/auth/login", json={
        "email": "customer@novamart.demo",
        "password": "Customer@123"
    })
    assert cust_login.status_code == 200
    cust_token = cust_login.json()["access_token"]
    cust_headers = {"Authorization": f"Bearer {cust_token}"}

    assert client.get("/api/agent/tickets", headers=cust_headers).status_code == 403
    assert client.get("/api/admin/analytics", headers=cust_headers).status_code == 403
    assert client.get("/api/admin/evals", headers=cust_headers).status_code == 403
    print("[PASS] Customer login succeeded & RBAC blocked customer from staff routes (HTTP 403).")

    # 4. Customer registration endpoint works
    unique_email = f"demo_{uuid.uuid4().hex[:6]}@novamart.demo"
    reg = client.post("/api/auth/register", json={
        "email": unique_email,
        "name": "Test User",
        "password": "Password123!"
    })
    assert reg.status_code == 200
    assert reg.json()["user"]["role"] == "customer"
    print(f"[PASS] Customer registration verified ({unique_email}).")

    # 5. Normal customer query (Autonomous Resolution)
    sess_ok = f"sess_ok_{uuid.uuid4().hex[:6]}"
    res = client.post("/api/chat", headers=cust_headers, json={
        "message": "What is your refund policy?",
        "session_id": sess_ok,
    })
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "REFUND"
    assert data["confidence"] >= 0.65
    assert data["needs_escalation"] is False
    print(f"[PASS] Autonomous query: Intent={data['intent']}, Conf={data['confidence']}, Mode={data['generation_mode']}")

    # 6. Frustrated customer query (Auto-Escalation to Human Agent Desk)
    sess_esc = f"sess_esc_{uuid.uuid4().hex[:6]}"
    res2 = client.post("/api/chat", headers=cust_headers, json={
        "message": "I am furious, this is a scam! My card was double billed!",
        "session_id": sess_esc,
    })
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["needs_escalation"] is True
    assert data2["ticket_id"] is not None
    ticket_id = data2["ticket_id"]
    print(f"[PASS] Auto-escalation triggered: Ticket={ticket_id}, Sentiment={data2['sentiment']}")

    # 7. Customer feedback
    fb = client.post("/api/feedback", headers=cust_headers, json={
        "message_id": data["message_id"],
        "session_id": sess_ok,
        "rating": 1,
        "comment": "Clear answer"
    })
    assert fb.status_code == 200
    print("[PASS] Customer feedback recorded.")

    # 8. Agent Login & Desk Operations
    agent_login = client.post("/api/auth/login", json={
        "email": "agent@novamart.demo",
        "password": "Specialist@123"
    })
    assert agent_login.status_code == 200
    agent_headers = {"Authorization": f"Bearer {agent_login.json()['access_token']}"}

    tickets_res = client.get("/api/agent/tickets", headers=agent_headers)
    assert tickets_res.status_code == 200
    assert tickets_res.json()["count"] >= 1

    reply_res = client.post(f"/api/agent/tickets/{ticket_id}/reply", headers=agent_headers, json={
        "ticket_id": ticket_id,
        "reply_text": "Hello, I have verified and reversed the duplicate billing on your card.",
        "resolve": True
    })
    assert reply_res.status_code == 200
    assert reply_res.json()["status"] == "resolved"
    print(f"[PASS] Support Specialist resolved ticket {ticket_id}.")

    # 9. Admin Analytics & Honest Evals API
    analytics_res = client.get("/api/admin/analytics", headers=agent_headers)
    assert analytics_res.status_code == 200
    evals_res = client.get("/api/admin/evals", headers=agent_headers)
    assert evals_res.status_code == 200
    assert evals_res.json().get("available") is True
    print(f"[PASS] Staff Analytics & Honest Evals API verified (Pass Rate={evals_res.json().get('overall_pass_rate')}%).")

    print("=" * 70)
    print("ALL AUTH, RBAC, HITL & HONEST EVAL VERIFICATION TESTS PASSED!")
    print("=" * 70)


if __name__ == "__main__":
    test_hitl_and_auth_complete_flow()
