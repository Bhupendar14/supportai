import re
from typing import Optional, Dict, List

# Supported Intent Constants
INTENT_REFUND = "REFUND"
INTENT_DELIVERY = "DELIVERY"
INTENT_CANCELLATION = "CANCELLATION"
INTENT_PAYMENT = "PAYMENT"
INTENT_ACCOUNT = "ACCOUNT"
INTENT_GENERAL = "GENERAL"

SUPPORTED_INTENTS = [
    INTENT_REFUND,
    INTENT_DELIVERY,
    INTENT_CANCELLATION,
    INTENT_PAYMENT,
    INTENT_ACCOUNT,
    INTENT_GENERAL
]

# Mapping from Intent to Knowledge Base Document
INTENT_DOCUMENT_MAP = {
    INTENT_REFUND: "refund_policy.txt",
    INTENT_DELIVERY: "delivery_policy.txt",
    INTENT_CANCELLATION: "cancellation_policy.txt",
    INTENT_PAYMENT: "payment_policy.txt",
    INTENT_ACCOUNT: "account_policy.txt"
}

# Weighted keywords and patterns for fast, deterministic intent routing
INTENT_PATTERNS = {
    INTENT_CANCELLATION: [
        r"\bcancel\b", r"\bcancelling\b", r"\bcancellation\b", r"\bcancelled\b",
        r"\bstop\s+order\b", r"\bclose\s+order\b"
    ],
    INTENT_REFUND: [
        r"\brefund\b", r"\brefunds\b", r"\breturn\b", r"\breturns\b", r"\breturned\b",
        r"\bdamaged\b", r"\bdefective\b", r"\bbroken\b", r"\bcracked\b",
        r"\breplace\b", r"\breplacement\b", r"\bmoney\s*back\b", r"\bwarranty\b"
    ],
    INTENT_DELIVERY: [
        r"\bdelivery\b", r"\bdeliver\b", r"\bdelivered\b", r"\bdelivering\b",
        r"\bshipping\b", r"\bship\b", r"\bshipped\b", r"\bshipment\b",
        r"\bpackage\b", r"\bparcel\b", r"\bcourier\b", r"\btracking\b",
        r"\btrack\b", r"\btransit\b", r"\barrive\b", r"\barrival\b",
        r"\bhow\s+long\b.*\b(take|arrive|reach)\b"
    ],
    INTENT_PAYMENT: [
        r"\bpayment\b", r"\bpayments\b", r"\bpay\b", r"\bpaying\b", r"\bpaid\b",
        r"\bcard\b", r"\bcards\b", r"\bcredit\b", r"\bdebit\b", r"\bcheckout\b",
        r"\bcharge\b", r"\bcharged\b", r"\bcharges\b", r"\bbilling\b",
        r"\bwallet\b", r"\bupi\b", r"\bnet\s*banking\b", r"\bcod\b",
        r"\bcash\s+on\s+delivery\b", r"\bduplicate\b", r"\bdouble\s+charge\b"
    ],
    INTENT_ACCOUNT: [
        r"\baccount\b", r"\bpassword\b", r"\bpasswords\b", r"\blogin\b",
        r"\blogged\b", r"\bsign\s*in\b", r"\blockout\b", r"\blocked\b",
        r"\bunlock\b", r"\breset\b", r"\bforgot\b", r"\bprofile\b",
        r"\baddress\s+book\b", r"\bemail\s+address\b", r"\bdelete\s+account\b"
    ]
}


def route_intent(query: str) -> str:
    """
    Classifies a customer inquiry into one of the supported intents:
    REFUND, DELIVERY, CANCELLATION, PAYMENT, ACCOUNT, GENERAL.
    Uses pattern matching and keyword scoring for reliable, deterministic routing.
    """
    if not query or not isinstance(query, str) or not query.strip():
        return INTENT_GENERAL

    normalized_query = query.strip().lower()

    # Calculate intent match scores
    scores: Dict[str, int] = {intent: 0 for intent in INTENT_PATTERNS}

    for intent, patterns in INTENT_PATTERNS.items():
        for pattern in patterns:
            matches = re.findall(pattern, normalized_query)
            scores[intent] += len(matches) * 2

    # Find intent with highest score
    best_intent, max_score = max(scores.items(), key=lambda item: item[1])

    if max_score > 0:
        return best_intent

    return INTENT_GENERAL


def get_target_document_for_intent(intent: str) -> Optional[str]:
    """
    Returns the target knowledge document associated with an intent,
    or None if the intent is GENERAL.
    """
    return INTENT_DOCUMENT_MAP.get(intent)
