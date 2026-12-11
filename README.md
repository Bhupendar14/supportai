# SupportAI — Hosted RAG & Human-in-the-Loop Customer Support Platform

SupportAI is a full-stack AI Customer Support platform featuring authenticated role-based access, semantic RAG with ChromaDB (`all-MiniLM-L6-v2` / configurable embeddings), intent routing, Gemini 3.5 grounded synthesis, a Human-in-the-Loop (HITL) escalation & Live Agent Desk, and a 24-case honest evaluation suite.

---

## Architecture Overview

```
Customer / Specialist Login (JWT / PBKDF2 Auth)
   ↓
React Platform UI (Customer Chat | Live Agent Desk | Analytics | Honest Evals | Knowledge)
   ↓
FastAPI Backend (CORS + Bearer Auth + RBAC)
   ↓
Intent Router + Sentiment & Confidence Scorer (hitl.py)
   ↓
ChromaDB Vector Store (384-dim MiniLM embeddings, auto-indexed on startup)
   ↓
Gemini 3.5 Flash (or similarity-thresholded offline grounded fallback)
   ↓
Autonomous Reply  ──OR──  Escalation Ticket -> Live Agent Desk -> Customer Thread
```

---

## Demo Login Credentials

Seeded automatically on startup in `backend/db.py`:

| Role | Email | Password | Access |
| :--- | :--- | :--- | :--- |
| **Customer** | `customer@novamart.demo` | `Customer@123` | Customer Chat, Feedback, Escalation |
| **Support Specialist** | `agent@novamart.demo` | `Specialist@123` | Full Platform (Chat, Live Agent Desk, Analytics, Honest Evals, Knowledge Upload) |
| **Admin** | `admin@novamart.demo` | `Admin@123` | Full Platform |

Customers can also register new accounts via the **Create Customer Account** tab (`POST /api/auth/register`).

---

## Hosting & Deployment Guide (No Local Runs Required)

### 1. Backend Deployment (Render / Railway / Docker)
Ready-to-use `backend/Dockerfile` and `render.yaml` are included.
1. Push `support-ai/` to GitHub.
2. Create a new Web Service on **Render** (using `render.yaml` or Docker runtime pointing to `backend/Dockerfile` with repo root context).
3. Configure environment variables:
   - `CORS_ORIGINS=https://<your-vercel-app>.vercel.app`
   - `JWT_SECRET=<strong-random-secret>`
   - `EMBEDDING_PROVIDER=chroma_default`
   - `GEMINI_API_KEY=AIzaSy...` *(Google AI Studio key; set `DEMO_MODE=true` only if no key is provided)*
   - `GEMINI_MODEL=gemini-3.5-flash`
4. On boot, FastAPI automatically ingests `knowledge/*.txt` into ChromaDB if the collection is empty.

### 2. Frontend Deployment (Vercel / Netlify)
`frontend/vercel.json` is configured for Vite SPA routing.
1. Import `support-ai/frontend` in **Vercel**.
2. Set environment variable:
   - `API_URL=https://<your-hosted-backend>.onrender.com`
3. Deploy and verify `GET https://<backend>/health` and live login at your Vercel URL.

---

## Honest Evaluation Suite

Run the 24-case multi-slice evaluation suite (covers standard queries, hard paraphrases, unseen out-of-scope, prompt-injection adversarial tests, and HITL escalations):

```bash
cd backend
python -m evaluation.run
```

Results are saved to `backend/evaluation/latest_report.json` and displayed inside the **Honest Evals** tab for authenticated staff.
