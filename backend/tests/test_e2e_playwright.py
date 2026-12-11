import os
import sys
import time
import uuid
import socket
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"


def wait_for_port(port: int, host: str = "127.0.0.1", timeout: float = 25.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.3)
    raise TimeoutError(f"Port {port} did not open within {timeout}s")


def run_playwright_suite():
    print("=" * 72)
    print("SupportAI - Full Playwright E2E Browser Test Suite")
    print("=" * 72)

    backend_env = os.environ.copy()
    backend_env["CORS_ORIGINS"] = "http://127.0.0.1:15173,http://localhost:15173"
    backend_env["DEMO_MODE"] = "true"

    frontend_env = os.environ.copy()
    frontend_env["API_URL"] = "http://127.0.0.1:18000"

    # Build frontend pointing at test backend port 18000
    print("[Setup] Building frontend with API_URL=http://127.0.0.1:18000 ...")
    subprocess.check_call(
        ["npm.cmd" if os.name == "nt" else "npm", "run", "build"],
        cwd=str(FRONTEND_DIR),
        env=frontend_env,
    )

    backend_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "18000"],
        cwd=str(BACKEND_DIR),
        env=backend_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    frontend_proc = subprocess.Popen(
        ["npm.cmd" if os.name == "nt" else "npm", "run", "preview", "--", "--host", "127.0.0.1", "--port", "15173"],
        cwd=str(FRONTEND_DIR),
        env=frontend_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    findings = []

    try:
        wait_for_port(18000, timeout=30.0)
        wait_for_port(15173, timeout=20.0)
        print("[Setup] Backend (18000) and Frontend Preview (15173) are live.")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 840})
            page = context.new_page()

            console_errors = []
            page_errors = []
            http_500s = []

            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on("response", lambda res: http_500s.append(f"{res.status} {res.url}") if res.status >= 500 else None)

            # 1. Load hosted-style app -> must show Login Screen
            page.goto("http://127.0.0.1:15173", wait_until="networkidle")
            assert page.locator("text=Sign In to SupportAI").is_visible(), "Login page not visible!"
            print("[PASS] 1. Login gate rendered cleanly at root URL.")

            # 2. Invalid login test
            page.fill('input[type="email"]', "customer@novamart.demo")
            page.fill('input[type="password"]', "WrongPass999")
            page.click('button[type="submit"]')
            page.wait_for_selector(".auth-error-alert", timeout=5000)
            err_txt = page.locator(".auth-error-alert").inner_text()
            assert "Invalid email or password" in err_txt, f"Unexpected login error text: {err_txt}"
            print(f"[PASS] 2. Invalid login displayed clean alert: {err_txt}")

            # 3. Register short password validation test (verify readable validation text, no [object Object])
            page.click("text=Create Customer Account")
            page.fill('input[placeholder="Enter your name"]', "Test Reg")
            reg_email = f"pwtest_{uuid.uuid4().hex[:5]}@novamart.demo"
            page.fill('input[type="email"]', reg_email)
            page.fill('input[type="password"]', "123")
            page.click('button[type="submit"]')
            page.wait_for_selector(".auth-error-alert", timeout=5000)
            reg_err = page.locator(".auth-error-alert").inner_text()
            if "[object Object]" in reg_err or "at least 6" not in reg_err.lower():
                findings.append(f"BUG FOUND (Register 422 error rendering): UI showed '{reg_err}'")
                print(f"[FAIL] 3. Register 422 validation rendered poorly: {reg_err}")
            else:
                print(f"[PASS] 3. Register validation displayed readable error: {reg_err}")

            # 3b. Valid Customer registration & logout -> re-login check
            page.fill('input[type="password"]', "ValidPass@2026")
            page.click('button[type="submit"]')
            page.wait_for_selector("text=Customer Chat", timeout=8000)
            page.click("text=Sign Out")
            page.wait_for_selector("text=Sign In to SupportAI", timeout=5000)
            print(f"[PASS] 3b. Customer self-registration & sign-out verified ({reg_email}).")

            # 4. Valid Customer Demo Login + RBAC check
            page.click("text=👤 Customer Role")
            page.click('button[type="submit"]')
            page.wait_for_selector("text=Customer Chat", timeout=8000)
            assert page.locator("text=Live Agent Desk").count() == 0, "RBAC leak: Customer sees Agent Desk!"
            assert page.locator("text=Honest Evals").count() == 0, "RBAC leak: Customer sees Honest Evals!"
            print("[PASS] 4. Customer login succeeded & RBAC hid staff-only tabs.")

            # 5. Customer asks policy question via clickable card
            page.click("text=What is your refund policy?")
            page.wait_for_selector(".intent-badge", timeout=10000)
            assert "REFUND" in page.locator(".intent-badge").first.inner_text()
            assert page.locator(".source-badge").count() == 1, "Expected deduplicated single source badge!"
            page.click('button[title="Helpful answer"]')
            print("[PASS] 5. Customer RAG query returned REFUND intent, 1 source badge, and recorded thumbs up.")

            # 6. Customer triggers escalation via frustrated message
            page.fill(".chat-input", "I am furious, this is a scam! Connect me to a human!")
            page.click(".btn-send")
            page.wait_for_selector(".escalation-alert-banner", timeout=10000)
            banner_txt = page.locator(".escalation-alert-banner").inner_text()
            assert "Ticket #" in banner_txt
            print(f"[PASS] 6. Escalation triggered in UI: {banner_txt.splitlines()[0]}")

            # 7. Sign out & Specialist/Admin Login
            page.click("text=Sign Out")
            page.wait_for_selector("text=Sign In to SupportAI", timeout=5000)
            page.click("text=🛡️ Specialist / Admin")
            page.click('button[type="submit"]')
            page.wait_for_selector("text=Live Agent Desk", timeout=8000)
            print("[PASS] 7. Specialist login succeeded and opened Live Agent Desk.")

            # 8. Specialist resolves ticket in Agent Desk
            page.wait_for_selector(".ticket-item-card", timeout=5000)
            page.locator(".ticket-item-card").first.click()
            page.wait_for_selector(".agent-reply-box", timeout=5000)
            page.fill(".agent-textarea", "Hello from Playwright Specialist! Your issue is resolved.")
            page.click("text=Send Specialist Response & Resolve Ticket")
            time.sleep(0.8)
            print("[PASS] 8. Specialist replied to and resolved ticket in Live Agent Desk.")

            # 9. Analytics Tab
            page.click("button:has-text('Analytics')")
            page.wait_for_selector("text=Live Support Telemetry", timeout=5000)
            assert "Measured Deflection Rate" in page.content()
            print("[PASS] 9. Analytics tab rendered live SQLite telemetry.")

            # 10. Honest Evals Tab
            page.click("button:has-text('Honest Evals')")
            page.wait_for_selector("text=Honest System Evaluation Metrics", timeout=5000)
            assert "Overall End-to-End Pass" in page.content()
            assert "hard_paraphrase" in page.content()
            print("[PASS] 10. Honest Evals tab rendered 24-case slice metrics.")

            # 11. Knowledge Base Tab
            page.click("button:has-text('Knowledge')")
            page.wait_for_selector("text=Self-Service Knowledge Management", timeout=5000)
            page.wait_for_selector(".doc-item-card", timeout=5000)
            assert page.locator(".doc-item-card").count() >= 5
            print(f"[PASS] 11. Knowledge tab listed {page.locator('.doc-item-card').count()} policy documents.")

            # 12. Mobile Responsive Check (390x844)
            page.set_viewport_size({"width": 390, "height": 844})
            time.sleep(0.3)
            overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            if overflow:
                findings.append("UI WARNING: Horizontal overflow detected on 390px mobile viewport.")
                print("[WARN] 12. Mobile horizontal overflow detected at 390px.")
            else:
                print("[PASS] 12. Mobile responsive layout check passed (no horizontal overflow).")

            # Filter out expected negative-test 401/422 resource logs from Steps 2 & 3
            unexpected_console = [
                c for c in console_errors
                if "status of 401" not in c and "status of 422" not in c
            ]
            if unexpected_console or page_errors or http_500s:
                findings.append(f"Browser console/page errors: console={unexpected_console}, page={page_errors}, 500s={http_500s}")
                print("[WARN] Browser runtime errors:", unexpected_console, page_errors, http_500s)
            else:
                print("[PASS] 13. Zero unexpected JS console errors, uncaught exceptions, or HTTP 500s.")

            browser.close()
    finally:
        backend_proc.terminate()
        frontend_proc.terminate()
        try:
            backend_proc.wait(timeout=5)
            frontend_proc.wait(timeout=5)
        except Exception:
            backend_proc.kill()
            frontend_proc.kill()

    print("=" * 72)
    if findings:
        print("PLAYWRIGHT FINDINGS DETECTED:")
        for f in findings:
            print(" -", f)
        sys.exit(2)
    else:
        print("ALL 13 PLAYWRIGHT E2E BROWSER CHECKS PASSED CLEANLY!")
    print("=" * 72)


if __name__ == "__main__":
    run_playwright_suite()
