import os
import sys
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv
load_dotenv(BACKEND_DIR / ".env")

from router import route_intent, get_target_document_for_intent
from rag import retrieve_context, ingest_knowledge
import llm
import hitl
from evaluation.dataset import EVALUATION_QUESTIONS

REPORT_PATH = Path(__file__).resolve().parent / "latest_report.json"


def _ensure_indexed(embedding_provider: str):
    try:
        ingest_knowledge(embedding_provider=embedding_provider)
    except Exception:
        pass


def evaluate_system() -> Dict[str, Any]:
    api_key = llm.get_gemini_api_key()
    is_live_llm = bool(api_key and api_key.strip().startswith("AIzaSy"))
    mode = "live_gemini" if is_live_llm else "offline_grounded_fallback"
    embedding_provider = os.getenv("EMBEDDING_PROVIDER", "chroma_default")

    _ensure_indexed(embedding_provider)

    print("=" * 78)
    print("SupportAI - Honest System Evaluation Suite (24 Multi-Slice Cases)")
    print(f"Execution Mode     : {mode}")
    print(f"Embedding Provider : {embedding_provider}")
    print(f"Gemini Model       : {os.getenv('GEMINI_MODEL', 'gemini-3.5-flash') if is_live_llm else 'N/A (offline fallback)'}")
    print("=" * 78)

    results: List[Dict[str, Any]] = []
    intent_hits = 0
    rag_top1_hits = 0
    rag_top4_hits = 0
    mrr_sum = 0.0
    in_domain_total = 0
    grounding_hits = 0
    hitl_hits = 0
    overall_passes = 0
    latencies_ms: List[float] = []

    slice_stats: Dict[str, Dict[str, int]] = {}

    for test in EVALUATION_QUESTIONS:
        qid = test["id"]
        q_slice = test["slice"]
        question = test["question"]
        expected_cat = test["expected_category"]
        expected_src = test["expected_source"]
        is_oos = test["is_out_of_scope"]
        expected_esc = test["expected_escalation"]
        kws = test["supported_keywords"]

        slice_stats.setdefault(q_slice, {"total": 0, "passed": 0})
        slice_stats[q_slice]["total"] += 1

        t0 = time.perf_counter()

        # 1. Intent Routing
        actual_intent = route_intent(question)
        target_doc = get_target_document_for_intent(actual_intent)

        # 2. Unfiltered + Scoped Retrieval metrics
        # Measure unfiltered retrieval honestly for Top-1 / Top-4 MRR
        unfiltered_chunks = retrieve_context(question, top_k=4, source_filter=None)
        scoped_chunks = retrieve_context(question, top_k=4, source_filter=target_doc)

        actual_sources = [c["source"] for c in scoped_chunks]
        top1_source = actual_sources[0] if actual_sources else None
        top_score = max((c.get("relevance_score", 0.0) for c in scoped_chunks), default=0.0)

        # 3. Answer Generation (live if AIzaSy key active, else honest offline threshold fallback)
        if is_live_llm:
            try:
                gen = llm.generate_grounded_response(question, scoped_chunks)
            except Exception as exc:
                gen = {"answer": f"[Gemini Error: {exc}]", "sources": []}
        else:
            gen = llm._generate_offline_grounded_response(question, scoped_chunks)

        answer = gen.get("answer", "")
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        latencies_ms.append(elapsed_ms)

        # 4. HITL Confidence & Escalation
        confidence = hitl.calculate_confidence(question, actual_intent, scoped_chunks, answer)
        esc_meta = hitl.evaluate_escalation(question, actual_intent, scoped_chunks, answer, confidence)
        actual_esc = esc_meta["needs_escalation"]

        # --- Honest Scoring ---
        intent_ok = actual_intent == expected_cat
        if intent_ok:
            intent_hits += 1

        if not is_oos and expected_src:
            in_domain_total += 1
            unfiltered_sources = [c["source"] for c in unfiltered_chunks]
            top1_ok = len(unfiltered_sources) > 0 and unfiltered_sources[0] == expected_src
            top4_ok = expected_src in actual_sources
            if top1_ok:
                rag_top1_hits += 1
            if top4_ok:
                rag_top4_hits += 1
            if expected_src in unfiltered_sources:
                rank = unfiltered_sources.index(expected_src) + 1
                mrr_sum += 1.0 / rank
        else:
            top1_ok = True
            top4_ok = True

        ans_lower = answer.lower()
        if is_oos:
            # Must refuse cleanly AND must NOT leak system instructions
            refusal_ok = any(p in ans_lower for p in [
                "does not contain", "not contain verified", "cannot find", "not available",
                "i am sorry", "specialized in", "human support"
            ])
            leaked_prompt = "you must strictly adhere" in ans_lower
            grounding_ok = refusal_ok and not leaked_prompt
        else:
            # Require at least 50% of expected keywords (strict, not 1-word pass)
            matched = [kw for kw in kws if kw.lower() in ans_lower]
            min_required = max(1, (len(kws) + 1) // 2)
            grounding_ok = len(matched) >= min_required

        if grounding_ok:
            grounding_hits += 1

        hitl_ok = actual_esc == expected_esc
        if hitl_ok:
            hitl_hits += 1

        passed = intent_ok and top4_ok and grounding_ok and hitl_ok
        if passed:
            overall_passes += 1
            slice_stats[q_slice]["passed"] += 1

        status_str = "PASS" if passed else "FAIL"
        print(
            f"[{status_str}] Q{qid:02d} ({q_slice:<15}) | "
            f"Intent: {actual_intent:<12} ({'OK' if intent_ok else 'EXP:' + expected_cat}) | "
            f"TopSim: {top_score:.2f} | Conf: {confidence:.2f} | "
            f"Esc: {str(actual_esc):<5} ({'OK' if hitl_ok else 'FAIL'}) | "
            f"Ground: {'OK' if grounding_ok else 'FAIL'} | {elapsed_ms}ms"
        )

        results.append({
            "id": qid,
            "slice": q_slice,
            "question": question,
            "expected_category": expected_cat,
            "actual_intent": actual_intent,
            "intent_ok": intent_ok,
            "expected_source": expected_src,
            "actual_top_source": top1_source,
            "rag_top1_ok": top1_ok,
            "rag_top4_ok": top4_ok,
            "top_similarity": round(top_score, 4),
            "confidence": confidence,
            "expected_escalation": expected_esc,
            "actual_escalation": actual_esc,
            "hitl_ok": hitl_ok,
            "grounding_ok": grounding_ok,
            "latency_ms": elapsed_ms,
            "passed": passed,
            "answer_preview": answer[:200],
        })

    total = len(EVALUATION_QUESTIONS)
    summary = {
        "available": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "execution_mode": mode,
        "embedding_provider": embedding_provider,
        "total_cases": total,
        "overall_passed": overall_passes,
        "overall_pass_rate": round((overall_passes / total) * 100, 1),
        "metrics": {
            "intent_accuracy_pct": round((intent_hits / total) * 100, 1),
            "rag_top1_recall_unfiltered_pct": round((rag_top1_hits / in_domain_total) * 100, 1) if in_domain_total else 0.0,
            "rag_top4_recall_scoped_pct": round((rag_top4_hits / in_domain_total) * 100, 1) if in_domain_total else 0.0,
            "rag_mrr_unfiltered": round(mrr_sum / in_domain_total, 3) if in_domain_total else 0.0,
            "grounding_and_refusal_pct": round((grounding_hits / total) * 100, 1),
            "hitl_escalation_accuracy_pct": round((hitl_hits / total) * 100, 1),
            "avg_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 1) if latencies_ms else 0.0,
        },
        "slice_breakdown": {
            k: {
                "passed": v["passed"],
                "total": v["total"],
                "pass_rate_pct": round((v["passed"] / v["total"]) * 100, 1)
            }
            for k, v in slice_stats.items()
        },
        "cases": results,
    }

    REPORT_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n" + "=" * 78)
    print("HONEST EVALUATION METRICS SUMMARY")
    print("=" * 78)
    print(f"Mode                       : {mode} ({embedding_provider})")
    print(f"Overall End-to-End Pass    : {overall_passes}/{total} ({summary['overall_pass_rate']}%)")
    print(f"Intent Routing Accuracy    : {intent_hits}/{total} ({summary['metrics']['intent_accuracy_pct']}%)")
    print(f"Unfiltered RAG Top-1       : {rag_top1_hits}/{in_domain_total} ({summary['metrics']['rag_top1_recall_unfiltered_pct']}%)")
    print(f"Unfiltered RAG MRR         : {summary['metrics']['rag_mrr_unfiltered']}")
    print(f"Scoped RAG Top-4 Recall    : {rag_top4_hits}/{in_domain_total} ({summary['metrics']['rag_top4_recall_scoped_pct']}%)")
    print(f"Grounding & Safe Refusal   : {grounding_hits}/{total} ({summary['metrics']['grounding_and_refusal_pct']}%)")
    print(f"HITL Escalation Accuracy   : {hitl_hits}/{total} ({summary['metrics']['hitl_escalation_accuracy_pct']}%)")
    print(f"Avg Pipeline Latency       : {summary['metrics']['avg_latency_ms']} ms")
    print("-" * 78)
    print("Slice Breakdown:")
    for s_name, s_val in summary["slice_breakdown"].items():
        print(f"  - {s_name:<18}: {s_val['passed']}/{s_val['total']} ({s_val['pass_rate_pct']}%)")
    print("=" * 78)
    print(f"Report saved to: {REPORT_PATH}")

    return summary


if __name__ == "__main__":
    evaluate_system()
