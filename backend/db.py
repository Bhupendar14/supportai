import sqlite3
import json
import os
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
import auth

DB_PATH = Path(os.getenv("SUPPORT_AI_DB", Path(__file__).resolve().parent / "support_ai.db"))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_db_connection() -> sqlite3.Connection:
    """Creates a connection to SQLite database with Row factory."""
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initializes tables for Conversations, Messages, Tickets, and Feedback."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.executescript("""
    CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,
        customer_name TEXT DEFAULT 'Guest Customer',
        status TEXT DEFAULT 'bot_active',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        sender TEXT NOT NULL,
        text TEXT NOT NULL,
        intent TEXT,
        confidence REAL DEFAULT 1.0,
        sources_json TEXT DEFAULT '[]',
        needs_escalation INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        FOREIGN KEY (conversation_id) REFERENCES conversations(id)
    );

    CREATE TABLE IF NOT EXISTS tickets (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        customer_query TEXT NOT NULL,
        intent TEXT NOT NULL,
        status TEXT DEFAULT 'waiting_for_agent',
        priority TEXT DEFAULT 'medium',
        confidence_score REAL NOT NULL,
        sentiment_flag TEXT DEFAULT 'neutral',
        ai_draft_response TEXT,
        assigned_agent TEXT,
        resolution_notes TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (conversation_id) REFERENCES conversations(id)
    );

    CREATE TABLE IF NOT EXISTS feedback (
        id TEXT PRIMARY KEY,
        message_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        rating INTEGER NOT NULL,
        comment TEXT,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'customer',
        created_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id);
    CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
    CREATE INDEX IF NOT EXISTS idx_tickets_created ON tickets(created_at);
    CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
    """)

    # Seed standard demo accounts if users table is empty (or missing defaults)
    now = _utc_now_iso()
    demo_accounts = [
        ("usr_customer_demo", "customer@novamart.demo", "Maya Lin", "Customer@123", "customer"),
        ("usr_agent_demo", "agent@novamart.demo", "Specialist Alex", "Specialist@123", "agent"),
        ("usr_admin_demo", "admin@novamart.demo", "Admin Lead", "Admin@123", "admin"),
    ]
    for uid, email, name, raw_pw, role in demo_accounts:
        cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
        if not cursor.fetchone():
            cursor.execute(
                "INSERT INTO users (id, email, name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (uid, email, name, auth.hash_password(raw_pw), role, now)
            )

    conn.commit()
    conn.close()


# Initialize database automatically on import
init_db()


# --------------------------------------------------------------------------
# Conversation Operations
# --------------------------------------------------------------------------

def get_or_create_conversation(conv_id: str, customer_name: str = "Guest Customer") -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,))
    row = cursor.fetchone()

    if row:
        conv = dict(row)
        conn.close()
        return conv

    now = _utc_now_iso()
    cursor.execute(
        "INSERT INTO conversations (id, customer_name, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (conv_id, customer_name, "bot_active", now, now)
    )
    conn.commit()
    conn.close()
    return {
        "id": conv_id,
        "customer_name": customer_name,
        "status": "bot_active",
        "created_at": now,
        "updated_at": now
    }


def update_conversation_status(conv_id: str, status: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    now = _utc_now_iso()
    cursor.execute(
        "UPDATE conversations SET status = ?, updated_at = ? WHERE id = ?",
        (status, now, conv_id)
    )
    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Message Operations
# --------------------------------------------------------------------------

def save_message(
    msg_id: str,
    conv_id: str,
    sender: str,
    text: str,
    intent: Optional[str] = None,
    confidence: float = 1.0,
    sources: Optional[List[Dict[str, Any]]] = None,
    needs_escalation: bool = False
) -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    now = _utc_now_iso()
    sources_json = json.dumps(sources or [])

    cursor.execute("""
        INSERT INTO messages (id, conversation_id, sender, text, intent, confidence, sources_json, needs_escalation, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (msg_id, conv_id, sender, text, intent, confidence, sources_json, 1 if needs_escalation else 0, now))

    conn.commit()
    conn.close()

    return {
        "id": msg_id,
        "conversation_id": conv_id,
        "sender": sender,
        "text": text,
        "intent": intent,
        "confidence": confidence,
        "sources": sources or [],
        "needs_escalation": needs_escalation,
        "created_at": now
    }


def get_messages_for_conversation(conv_id: str) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC", (conv_id,))
    rows = cursor.fetchall()
    conn.close()

    results = []
    for r in rows:
        d = dict(r)
        d["sources"] = json.loads(d.get("sources_json") or "[]")
        d["needs_escalation"] = bool(d.get("needs_escalation"))
        results.append(d)
    return results


# --------------------------------------------------------------------------
# Ticket (HITL Escalation) Operations
# --------------------------------------------------------------------------

def create_or_update_ticket(
    ticket_id: str,
    conv_id: str,
    customer_query: str,
    intent: str,
    confidence_score: float,
    sentiment_flag: str = "neutral",
    priority: str = "medium",
    ai_draft_response: Optional[str] = None
) -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    now = _utc_now_iso()

    cursor.execute("SELECT id FROM tickets WHERE id = ? OR conversation_id = ?", (ticket_id, conv_id))
    existing = cursor.fetchone()

    if existing:
        tid = existing["id"]
        cursor.execute("""
            UPDATE tickets
            SET customer_query = ?, intent = ?, confidence_score = ?, sentiment_flag = ?,
                priority = ?, ai_draft_response = ?, status = 'waiting_for_agent', updated_at = ?
            WHERE id = ?
        """, (customer_query, intent, confidence_score, sentiment_flag, priority, ai_draft_response, now, tid))
        ticket_id = tid
    else:
        cursor.execute("""
            INSERT INTO tickets (id, conversation_id, customer_query, intent, status, priority,
                                confidence_score, sentiment_flag, ai_draft_response, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'waiting_for_agent', ?, ?, ?, ?, ?, ?)
        """, (ticket_id, conv_id, customer_query, intent, priority, confidence_score, sentiment_flag, ai_draft_response, now, now))

    # Also update conversation state
    cursor.execute("UPDATE conversations SET status = 'waiting_for_agent', updated_at = ? WHERE id = ?", (now, conv_id))

    conn.commit()
    conn.close()

    return {
        "id": ticket_id,
        "conversation_id": conv_id,
        "customer_query": customer_query,
        "intent": intent,
        "status": "waiting_for_agent",
        "priority": priority,
        "confidence_score": confidence_score,
        "sentiment_flag": sentiment_flag,
        "ai_draft_response": ai_draft_response,
        "created_at": now
    }


def list_tickets(status: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    if status and status != "all":
        cursor.execute("SELECT * FROM tickets WHERE status = ? ORDER BY created_at DESC", (status,))
    else:
        cursor.execute("SELECT * FROM tickets ORDER BY created_at DESC")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_ticket_by_id(ticket_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def resolve_ticket(ticket_id: str, agent_name: str, notes: Optional[str] = None) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    now = _utc_now_iso()
    cursor.execute("""
        UPDATE tickets
        SET status = 'resolved', assigned_agent = ?, resolution_notes = ?, updated_at = ?
        WHERE id = ?
    """, (agent_name, notes, now, ticket_id))

    cursor.execute("SELECT conversation_id FROM tickets WHERE id = ?", (ticket_id,))
    row = cursor.fetchone()
    if row:
        conv_id = row["conversation_id"]
        cursor.execute("UPDATE conversations SET status = 'resolved', updated_at = ? WHERE id = ?", (now, conv_id))

    conn.commit()
    conn.close()
    return True


# --------------------------------------------------------------------------
# Feedback & Analytics Operations
# --------------------------------------------------------------------------

def record_feedback(msg_id: str, conv_id: str, rating: int, comment: Optional[str] = None) -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    fb_id = f"fb_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
    now = _utc_now_iso()

    cursor.execute("""
        INSERT INTO feedback (id, message_id, conversation_id, rating, comment, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (fb_id, msg_id, conv_id, rating, comment, now))

    conn.commit()
    conn.close()
    return {"id": fb_id, "message_id": msg_id, "rating": rating, "comment": comment}


def get_analytics_summary() -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) as total FROM conversations")
    total_conversations = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) as total FROM tickets")
    total_tickets = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) as resolved FROM tickets WHERE status = 'resolved'")
    resolved_tickets = cursor.fetchone()["resolved"]

    cursor.execute("SELECT COUNT(*) as waiting FROM tickets WHERE status = 'waiting_for_agent'")
    waiting_tickets = cursor.fetchone()["waiting"]

    cursor.execute("SELECT COUNT(*) as pos FROM feedback WHERE rating > 0")
    positive_ratings = cursor.fetchone()["pos"]

    cursor.execute("SELECT COUNT(*) as neg FROM feedback WHERE rating < 0")
    negative_ratings = cursor.fetchone()["neg"]

    total_feedback = positive_ratings + negative_ratings
    csat = round((positive_ratings / total_feedback) * 100, 1) if total_feedback > 0 else 100.0

    # Deflection Rate: % of conversations handled without escalating to tickets
    deflection_rate = round(((total_conversations - total_tickets) / total_conversations) * 100, 1) if total_conversations > 0 else 100.0
    if deflection_rate < 0:
        deflection_rate = 0.0

    # Intent Breakdown
    cursor.execute("SELECT intent, COUNT(*) as cnt FROM messages WHERE sender = 'user' AND intent IS NOT NULL GROUP BY intent ORDER BY cnt DESC")
    intent_stats = {r["intent"]: r["cnt"] for r in cursor.fetchall()}

    # Conversation status breakdown
    cursor.execute("SELECT status, COUNT(*) as cnt FROM conversations GROUP BY status")
    status_stats = {r["status"]: r["cnt"] for r in cursor.fetchall()}

    conn.close()

    return {
        "total_conversations": total_conversations,
        "total_tickets": total_tickets,
        "resolved_tickets": resolved_tickets,
        "waiting_tickets": waiting_tickets,
        "deflection_rate": deflection_rate,
        "csat_score": csat,
        "positive_feedback": positive_ratings,
        "negative_feedback": negative_ratings,
        "total_feedback": total_feedback,
        "intent_breakdown": intent_stats,
        "status_breakdown": status_stats,
    }


# --------------------------------------------------------------------------
# User Authentication Operations
# --------------------------------------------------------------------------

def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(?)", (email.strip(),))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def create_user(email: str, name: str, password: str, role: str = "customer") -> Dict[str, Any]:
    clean_email = email.strip().lower()
    if get_user_by_email(clean_email):
        raise ValueError("An account with this email already exists.")

    conn = get_db_connection()
    cursor = conn.cursor()
    uid = f"usr_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
    now = _utc_now_iso()
    pw_hash = auth.hash_password(password)
    cursor.execute(
        "INSERT INTO users (id, email, name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (uid, clean_email, name.strip(), pw_hash, role, now)
    )
    conn.commit()
    conn.close()
    return {"id": uid, "email": clean_email, "name": name.strip(), "role": role, "created_at": now}
