import sys
import time
import json
import threading
import urllib.request
import urllib.error
import uvicorn
from main import app

def run_server():
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")

def send_request(url, method="GET", data=None, headers=None):
    if headers is None:
        headers = {}
    req_data = None
    if data is not None:
        req_data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    
    req = urllib.request.Request(url, data=req_data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, resp.headers, json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = body
        return e.code, e.headers, parsed

def main():
    # Start server in background thread
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()
    time.sleep(2)

    base_url = "http://127.0.0.1:8000"
    all_passed = True

    print("=== SupportAI Phase 2 Verification ===\n")

    # 1. Verify GET /health
    print("Test 1: GET /health")
    status, headers, body = send_request(f"{base_url}/health")
    print(f"Status: {status}, Response: {body}")
    assert status == 200, f"Expected 200, got {status}"
    assert body == {"status": "ok", "service": "support-ai"}, f"Unexpected body: {body}"
    print("[OK] Health check PASSED\n")

    # 2. Verify CORS headers
    print("Test 2: CORS configuration")
    status, headers, body = send_request(
        f"{base_url}/health",
        headers={"Origin": "http://localhost:5173"}
    )
    cors_origin = headers.get("access-control-allow-origin")
    print(f"Origin header: http://localhost:5173 -> Access-Control-Allow-Origin: {cors_origin}")
    assert cors_origin == "http://localhost:5173", f"CORS origin not returned correctly: {cors_origin}"
    print("[OK] CORS verification PASSED\n")

    # 3. Verify POST /api/chat with at least 3 test messages
    test_messages = [
        "hello",
        "How do I track my order?",
        "What is your refund policy?"
    ]

    for idx, msg in enumerate(test_messages, start=1):
        print(f"Test 3.{idx}: POST /api/chat with message='{msg}'")
        status, headers, body = send_request(
            f"{base_url}/api/chat",
            method="POST",
            data={"message": msg}
        )
        print(f"Status: {status}, Response: {json.dumps(body)}")
        assert status == 200, f"Expected 200, got {status}"
        assert "answer" in body, "Response missing 'answer' field"
        assert "source" in body, "Response missing 'source' field"
        assert body["answer"] == "Hello! I'm SupportAI. How can I help you?", f"Unexpected answer: {body['answer']}"
        assert body["source"] is None, f"Expected source to be None, got {body['source']}"
        print(f"[OK] Test message {idx} PASSED\n")

    # 4. Verify Error Handling
    print("Test 4: Error Handling - Empty message")
    status, headers, body = send_request(
        f"{base_url}/api/chat",
        method="POST",
        data={"message": ""}
    )
    print(f"Status: {status}, Response: {body}")
    assert status == 400, f"Expected 400, got {status}"
    assert body.get("detail") == "Message cannot be empty"
    print("[OK] Empty message error handling PASSED\n")

    print("Test 5: Error Handling - Whitespace message")
    status, headers, body = send_request(
        f"{base_url}/api/chat",
        method="POST",
        data={"message": "   "}
    )
    print(f"Status: {status}, Response: {body}")
    assert status == 400, f"Expected 400, got {status}"
    assert body.get("detail") == "Message cannot be empty"
    print("[OK] Whitespace message error handling PASSED\n")

    print("Test 6: Error Handling - Invalid payload (missing field)")
    status, headers, body = send_request(
        f"{base_url}/api/chat",
        method="POST",
        data={}
    )
    print(f"Status: {status}, Response: {body}")
    assert status == 422, f"Expected 422, got {status}"
    print("[OK] Invalid payload error handling PASSED\n")

    print("========================================")
    print("ALL PHASE 2 BACKEND & API TESTS PASSED!")
    print("========================================")

if __name__ == "__main__":
    main()
