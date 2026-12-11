import re
import uuid
from typing import Dict, Any, List, Optional, Tuple
import db

# Keywords that signal high urgency or frustrated sentiment
NEGATIVE_SENTIMENT_KEYWORDS = {
    "furious", "angry", "terrible", "horrible", "worst", "unacceptable",
    "scam", "cheat", "stolen", "lawyer", "sue", "legal", "police",
    "fraud", "ridiculous", "disgusted", "waste of money", "rip off"
}

# Keywords that explicitly request human agent intervention
HUMAN_AGENT_KEYWORDS = {
    "human", "agent", "representative", "real person", "speak to someone",
    "talk to someone", "operator", "specialist", "supervisor", "manager",
    "customer service person", "connect me"
}

# Hedge phrases in LLM answer signaling uncertainty
HEDGE_PHRASES = {
    "does not contain", "not available in the knowledge", "cannot find",
    "contact human customer support", "no matching policy", "i am sorry, but"
}


def analyze_sentiment_and_intent(query: str) -> Tuple[str, bool]:
    """
    Analyzes customer query for frustrated sentiment and explicit human escalation requests.
    Returns (sentiment_flag, is_explicit_human_request).
    """
    lower = query.lower()

    is_human_request = any(re.search(r"\b" + re.escape(kw) + r"\b", lower) for kw in HUMAN_AGENT_KEYWORDS)
    is_frustrated = any(re.search(r"\b" + re.escape(kw) + r"\b", lower) for kw in NEGATIVE_SENTIMENT_KEYWORDS)

    if is_frustrated:
        sentiment = "frustrated"
    elif is_human_request:
        sentiment = "urgent"
    else:
        sentiment = "neutral"

    return sentiment, is_human_request


def calculate_confidence(
    query: str,
    intent: str,
    context_chunks: List[Dict[str, Any]],
    llm_answer: str
) -> float:
    """
    Calculates composite confidence score σ ∈ [0.0, 1.0].
    Factors:
    - RAG top chunk relevance score (0 to 1)
    - Intent clarity (deduction for GENERAL/ambiguous)
    - Hedge detection in LLM answer
    - Sentiment and explicit request penalty
    """
    # 1. Base RAG retrieval score
    if context_chunks:
        top_chunk_score = context_chunks[0].get("relevance_score", 0.5)
        # Normalize score into [0.2, 0.95]
        rag_factor = min(max(top_chunk_score, 0.2), 0.95)
    else:
        rag_factor = 0.15

    # 2. Intent clarity factor
    if intent in ("REFUND", "DELIVERY", "CANCELLATION", "PAYMENT", "ACCOUNT"):
        intent_factor = 0.90
    else:
        intent_factor = 0.45

    # 3. LLM hedge penalty
    llm_lower = llm_answer.lower()
    hedge_penalty = 0.0
    for hedge in HEDGE_PHRASES:
        if hedge in llm_lower:
            hedge_penalty = 0.35
            break

    # 4. Sentiment / Human keyword penalty
    sentiment, is_human_req = analyze_sentiment_and_intent(query)
    sentiment_penalty = 0.0
    if is_human_req:
        sentiment_penalty = 0.40
    elif sentiment == "frustrated":
        sentiment_penalty = 0.30

    # Composite weighted calculation
    confidence = (0.45 * rag_factor) + (0.25 * intent_factor) + 0.30 - hedge_penalty - sentiment_penalty
    confidence = max(0.05, min(0.98, confidence))
    return round(confidence, 2)


def evaluate_escalation(
    query: str,
    intent: str,
    context_chunks: List[Dict[str, Any]],
    llm_answer: str,
    confidence: float
) -> Dict[str, Any]:
    """
    Determines whether a query needs Human-in-the-Loop intervention.
    Returns metadata including priority, reason, and draft response.
    """
    sentiment, is_human_req = analyze_sentiment_and_intent(query)

    needs_escalation = False
    priority = "medium"
    reason = "Autonomous resolution"

    if is_human_req:
        needs_escalation = True
        priority = "urgent"
        reason = "Customer explicitly requested human specialist"
    elif sentiment == "frustrated":
        needs_escalation = True
        priority = "high"
        reason = "Negative / frustrated customer sentiment detected"
    elif confidence < 0.52:
        needs_escalation = True
        priority = "medium"
        reason = f"Low confidence ({confidence:.2f}) or missing policy details"

    return {
        "needs_escalation": needs_escalation,
        "confidence": confidence,
        "sentiment": sentiment,
        "priority": priority,
        "reason": reason,
        "is_explicit_human_request": is_human_req
    }


def create_ticket_for_escalation(
    conv_id: str,
    customer_query: str,
    intent: str,
    confidence: float,
    sentiment: str,
    priority: str,
    ai_draft_response: str
) -> Dict[str, Any]:
    """Creates or updates a ticket in the database for the agent desk."""
    ticket_id = f"TICK-{uuid.uuid4().hex[:6].upper()}"
    return db.create_or_update_ticket(
        ticket_id=ticket_id,
        conv_id=conv_id,
        customer_query=customer_query,
        intent=intent,
        confidence_score=confidence,
        sentiment_flag=sentiment,
        priority=priority,
        ai_draft_response=ai_draft_response
    )


def handle_agent_reply(
    ticket_id: str,
    agent_name: str,
    reply_text: str,
    resolve: bool = True
) -> Dict[str, Any]:
    """
    Processes an intervention or message from a human support agent.
    Saves the agent message to the conversation and marks ticket resolved if requested.
    """
    ticket = db.get_ticket_by_id(ticket_id)
    if not ticket:
        raise ValueError(f"Ticket {ticket_id} not found")

    conv_id = ticket["conversation_id"]
    msg_id = f"msg_{uuid.uuid4().hex[:8]}"

    # Save agent message into conversation
    saved_msg = db.save_message(
        msg_id=msg_id,
        conv_id=conv_id,
        sender="agent",
        text=reply_text,
        intent=ticket["intent"],
        confidence=1.0,
        sources=[{"document": "Human Agent Verified", "relevance": f"Specialist {agent_name}"}]
    )

    if resolve:
        db.resolve_ticket(ticket_id, agent_name, notes=f"Handled by {agent_name}")
    else:
        db.update_conversation_status(conv_id, "agent_active")

    return {
        "ticket_id": ticket_id,
        "conversation_id": conv_id,
        "message": saved_msg,
        "status": "resolved" if resolve else "agent_active"
    }
