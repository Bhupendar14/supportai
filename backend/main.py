import os
import json
import uuid
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from dotenv import load_dotenv

# Load environment configuration
load_dotenv()

from router import route_intent, get_target_document_for_intent
import rag
from rag import retrieve_context
from llm import generate_grounded_response, GeminiNotConfiguredError, GeminiServiceError, get_gemini_api_key
import db
import hitl
import dynamic_ingest
import auth

EVAL_REPORT_PATH = Path(__file__).resolve().parent / "evaluation" / "latest_report.json"


def _ensure_knowledge_indexed() -> int:
    """
    Auto-indexes knowledge/ into ChromaDB on startup if collection is missing, empty,
    or incompatible with the configured embedding provider dimensions.
    """
    try:
        client = rag.get_chroma_client()
        ef = rag.get_embedding_function()
        col = client.get_collection(name=rag.COLLECTION_NAME, embedding_function=ef)
        count = col.count()
        if count > 0:
            # Verify vector dimension matches active embedding provider
            col.query(query_texts=["dimension check"], n_results=1)
            return count
    except Exception:
        pass
    try:
        return rag.ingest_knowledge()
    except Exception as exc:
        print(f"[SupportAI Startup Warning] Auto-ingestion skipped: {exc}")
        return 0


@asynccontextmanager
async def lifespan(app: FastAPI):
    indexed = _ensure_knowledge_indexed()
    print(f"[SupportAI Startup] ChromaDB collection '{rag.COLLECTION_NAME}' ready ({indexed} chunks).")
    yield


app = FastAPI(
    title="SupportAI Enterprise Platform",
    description="Hosted Customer Support AI Platform with Auth, RAG, Intent Routing, Human-in-the-Loop (HITL), and Honest Evals",
    version="1.1.0",
    lifespan=lifespan
)

# Configurable CORS for local dev + hosted frontend domains (Vercel / Netlify)
raw_origins = os.getenv(
    "CORS_ORIGINS",
    "https://customersupport-delta-two.vercel.app,http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
)
allowed_origins = [o.strip().rstrip("/") for o in raw_origins.split(",") if o.strip()]
allow_all = "*" in allowed_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if allow_all else allowed_origins,
    allow_origin_regex=None if allow_all else r"^https://([a-zA-Z0-9-]+\.)*vercel\.app$",
    allow_credentials=not allow_all,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------
# Request & Response Schemas
# --------------------------------------------------------------------------

class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    email: str
    name: str
    password: str = Field(..., min_length=6)


class SourceItem(BaseModel):
    document: str
    relevance: Optional[str] = None
    section: Optional[str] = None


class ChatRequest(BaseModel):
    message: str = Field(..., description="Customer message")
    session_id: Optional[str] = Field(None, description="Unique conversation session ID")
    customer_name: Optional[str] = Field(None, description="Optional customer name")


class ChatResponse(BaseModel):
    answer: str
    intent: str
    confidence: float
    sentiment: str
    needs_escalation: bool
    ticket_id: Optional[str] = None
    session_id: str
    sources: List[SourceItem] = []
    source: Optional[str] = None
    message_id: str
    generation_mode: str


class EscalateRequest(BaseModel):
    session_id: str
    reason: Optional[str] = "Customer requested human specialist"


class FeedbackRequest(BaseModel):
    message_id: str
    session_id: str
    rating: int = Field(..., description="1 for thumbs up, -1 for thumbs down")
    comment: Optional[str] = None
    escalate_to_human: bool = False


class AgentReplyRequest(BaseModel):
    ticket_id: str
    agent_name: Optional[str] = None
    reply_text: str
    resolve: bool = True


class KnowledgeUploadRequest(BaseModel):
    title: str
    content: str


# --------------------------------------------------------------------------
# Health & Auth Endpoints
# --------------------------------------------------------------------------

@app.get("/health")
def get_health():
    key = get_gemini_api_key()
    live_llm_ready = bool(key and key.strip().startswith("AIzaSy"))
    return {
        "status": "ok",
        "service": "support-ai",
        "version": "1.1.0",
        "hitl_enabled": True,
        "auth_enabled": True,
        "embedding_provider": os.getenv("EMBEDDING_PROVIDER", "chroma_default"),
        "live_llm_configured": live_llm_ready,
    }


@app.post("/api/auth/login")
def login(request: LoginRequest):
    user = db.get_user_by_email(request.email)
    if not user or not auth.verify_password(request.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    token = auth.create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "email": user["email"],
            "name": user["name"],
            "role": user["role"]
        }
    }


@app.post("/api/auth/register")
def register(request: RegisterRequest):
    try:
        user = db.create_user(
            email=request.email,
            name=request.name,
            password=request.password,
            role="customer"
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    token = auth.create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user
    }


@app.get("/api/auth/me")
def get_me(current_user: Dict[str, Any] = Depends(auth.get_current_user)):
    return {"user": current_user}


# --------------------------------------------------------------------------
# Customer Chat & Feedback Endpoints (Authenticated)
# --------------------------------------------------------------------------

@app.post("/api/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    current_user: Dict[str, Any] = Depends(auth.get_current_user)
):
    if not request.message or not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    # 1. Establish session ID and conversation record using authenticated identity
    session_id = request.session_id or f"sess_{uuid.uuid4().hex[:10]}"
    display_name = request.customer_name or current_user.get("name") or "Authenticated User"
    db.get_or_create_conversation(session_id, display_name)

    # 2. Intent Routing Layer
    intent = route_intent(request.message)
    target_doc = get_target_document_for_intent(intent)

    # 3. Retrieve relevant policy context scoped to intent category
    context_chunks = retrieve_context(
        query=request.message,
        top_k=4,
        source_filter=target_doc
    )

    # 4. Generate grounded response using Gemini / offline fallback
    key = get_gemini_api_key()
    is_live_key = bool(key and key.strip().startswith("AIzaSy"))
    try:
        result = generate_grounded_response(
            query=request.message,
            context_chunks=context_chunks
        )
    except GeminiNotConfiguredError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except GeminiServiceError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Unexpected error: {e}")

    raw_answer = result["answer"]
    raw_sources = result.get("sources", [])

    # Deduplicate sources by document name
    unique_sources = []
    seen_docs = set()
    for s in raw_sources:
        doc = s.get("document")
        if doc and doc not in seen_docs:
            seen_docs.add(doc)
            unique_sources.append(s)

    primary_source = ", ".join(sorted(seen_docs)) if seen_docs else None

    # 5. Human-in-the-Loop (HITL) Confidence & Escalation Evaluation
    confidence = hitl.calculate_confidence(
        query=request.message,
        intent=intent,
        context_chunks=context_chunks,
        llm_answer=raw_answer
    )

    escalation_meta = hitl.evaluate_escalation(
        query=request.message,
        intent=intent,
        context_chunks=context_chunks,
        llm_answer=raw_answer,
        confidence=confidence
    )

    needs_escalation = escalation_meta["needs_escalation"]
    sentiment = escalation_meta["sentiment"]
    ticket_id = None

    # 6. Save customer message to DB
    user_msg_id = f"msg_{uuid.uuid4().hex[:8]}"
    db.save_message(
        msg_id=user_msg_id,
        conv_id=session_id,
        sender="user",
        text=request.message,
        intent=intent,
        confidence=confidence,
        needs_escalation=needs_escalation
    )

    # 7. If escalation triggered, create ticket with pre-filled AI draft for human desk
    if needs_escalation:
        ticket = hitl.create_ticket_for_escalation(
            conv_id=session_id,
            customer_query=request.message,
            intent=intent,
            confidence=confidence,
            sentiment=sentiment,
            priority=escalation_meta["priority"],
            ai_draft_response=raw_answer
        )
        ticket_id = ticket["id"]

    # 8. Save assistant reply to DB
    assistant_msg_id = f"msg_{uuid.uuid4().hex[:8]}"
    db.save_message(
        msg_id=assistant_msg_id,
        conv_id=session_id,
        sender="assistant",
        text=raw_answer,
        intent=intent,
        confidence=confidence,
        sources=unique_sources,
        needs_escalation=needs_escalation
    )

    return {
        "answer": raw_answer,
        "intent": intent,
        "confidence": confidence,
        "sentiment": sentiment,
        "needs_escalation": needs_escalation,
        "ticket_id": ticket_id,
        "session_id": session_id,
        "sources": unique_sources,
        "source": primary_source,
        "message_id": assistant_msg_id,
        "generation_mode": "gemini_live" if is_live_key else "offline_grounded_fallback"
    }


@app.get("/api/chat/messages/{session_id}")
def get_chat_history(
    session_id: str,
    current_user: Dict[str, Any] = Depends(auth.get_current_user)
):
    """Retrieves conversation history for a given session."""
    conv = db.get_or_create_conversation(session_id, current_user.get("name", "Guest Customer"))
    messages = db.get_messages_for_conversation(session_id)
    return {
        "session_id": session_id,
        "status": conv.get("status", "bot_active"),
        "customer_name": conv.get("customer_name", "Guest Customer"),
        "messages": messages
    }


@app.post("/api/chat/escalate")
def escalate_chat(
    request: EscalateRequest,
    current_user: Dict[str, Any] = Depends(auth.get_current_user)
):
    """Manually escalates a chat session to human agent queue upon customer request."""
    db.get_or_create_conversation(request.session_id, current_user.get("name", "Customer"))
    messages = db.get_messages_for_conversation(request.session_id)

    last_user_query = "Customer requested human support"
    for m in reversed(messages):
        if m["sender"] == "user":
            last_user_query = m["text"]
            break

    ticket = hitl.create_ticket_for_escalation(
        conv_id=request.session_id,
        customer_query=last_user_query,
        intent="ESCALATED",
        confidence=0.0,
        sentiment="urgent",
        priority="urgent",
        ai_draft_response=None
    )

    db.save_message(
        msg_id=f"msg_{uuid.uuid4().hex[:8]}",
        conv_id=request.session_id,
        sender="system",
        text="A human customer support specialist has been notified and will assist you shortly.",
        needs_escalation=True
    )

    return {
        "status": "escalated",
        "ticket_id": ticket["id"],
        "session_id": request.session_id,
        "message": "Connected with human support queue. An agent will respond directly here."
    }


@app.post("/api/feedback")
def submit_feedback(
    request: FeedbackRequest,
    current_user: Dict[str, Any] = Depends(auth.get_current_user)
):
    """Records customer rating (thumbs up/down) with optional escalation on negative feedback."""
    fb = db.record_feedback(
        msg_id=request.message_id,
        conv_id=request.session_id,
        rating=request.rating,
        comment=request.comment
    )

    if request.rating < 0 and request.escalate_to_human:
        ticket = hitl.create_ticket_for_escalation(
            conv_id=request.session_id,
            customer_query=f"Negative feedback reported: {request.comment or 'Inaccurate answer'}",
            intent="FEEDBACK_ESCALATION",
            confidence=0.1,
            sentiment="frustrated",
            priority="high",
            ai_draft_response=None
        )
        return {"status": "recorded_and_escalated", "ticket_id": ticket["id"]}

    return {"status": "recorded", "feedback": fb}


# --------------------------------------------------------------------------
# Human Agent Desk Endpoints (Staff Role Required: agent / admin)
# --------------------------------------------------------------------------

@app.get("/api/agent/tickets")
def get_agent_tickets(
    status: Optional[str] = "all",
    staff_user: Dict[str, Any] = Depends(auth.require_staff_role)
):
    """Returns all escalation tickets for the human agent dashboard."""
    tickets = db.list_tickets(status=status)
    return {"tickets": tickets, "count": len(tickets)}


@app.get("/api/agent/tickets/{ticket_id}")
def get_ticket_details(
    ticket_id: str,
    staff_user: Dict[str, Any] = Depends(auth.require_staff_role)
):
    """Retrieves full ticket context including conversation transcript."""
    ticket = db.get_ticket_by_id(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")

    messages = db.get_messages_for_conversation(ticket["conversation_id"])
    return {
        "ticket": ticket,
        "conversation": messages
    }


@app.post("/api/agent/tickets/{ticket_id}/reply")
def reply_to_ticket(
    ticket_id: str,
    request: AgentReplyRequest,
    staff_user: Dict[str, Any] = Depends(auth.require_staff_role)
):
    """Sends a human specialist reply to the customer and optionally resolves the ticket."""
    agent_name = request.agent_name or staff_user.get("name") or "Support Specialist"
    try:
        res = hitl.handle_agent_reply(
            ticket_id=ticket_id,
            agent_name=agent_name,
            reply_text=request.reply_text,
            resolve=request.resolve
        )
        return res
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# --------------------------------------------------------------------------
# Admin, Analytics, Honest Evals & Dynamic Knowledge Endpoints (Staff Required)
# --------------------------------------------------------------------------

@app.get("/api/admin/analytics")
def get_analytics(staff_user: Dict[str, Any] = Depends(auth.require_staff_role)):
    """Returns business deflection metrics, CSAT scores, and ticket statistics."""
    return db.get_analytics_summary()


@app.get("/api/admin/evals")
def get_eval_report(staff_user: Dict[str, Any] = Depends(auth.require_staff_role)):
    """Returns the latest honest evaluation report JSON generated by evaluation.run."""
    if not EVAL_REPORT_PATH.exists():
        return {"available": False, "message": "Run `python -m evaluation.run` in backend/ to generate metrics."}
    try:
        return json.loads(EVAL_REPORT_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read evaluation report: {exc}")


@app.get("/api/admin/knowledge")
def get_knowledge_documents(staff_user: Dict[str, Any] = Depends(auth.require_staff_role)):
    """Lists all indexed knowledge base policy documents."""
    docs = dynamic_ingest.list_indexed_documents()
    return {"documents": docs, "count": len(docs)}


@app.post("/api/admin/knowledge/upload")
def upload_knowledge_document(
    request: KnowledgeUploadRequest,
    staff_user: Dict[str, Any] = Depends(auth.require_staff_role)
):
    """Dynamically ingests and indexes a new policy document into ChromaDB."""
    try:
        res = dynamic_ingest.ingest_custom_document(request.title, request.content)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
