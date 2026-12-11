# SupportAI - Knowledge Base Test Questions

This document contains sample customer support questions categorized according to the knowledge base policy documents. These questions will be used to evaluate intent routing and RAG retrieval in subsequent phases.

| # | Customer Question | Expected Category | Source Document | Key Policy Grounding |
|---|-------------------|-------------------|-----------------|----------------------|
| 1 | "Can I return an item 25 days after it was delivered?" | `refund` | `refund_policy.txt` | 30-day return window from delivery |
| 2 | "My package arrived with a cracked screen. What should I do?" | `refund` | `refund_policy.txt` | Notify within 48h with photos for free replacement or refund |
| 3 | "How long does standard delivery take to reach my home?" | `delivery` | `delivery_policy.txt` | Standard domestic ground is 3 to 5 business days |
| 4 | "Where can I find the tracking number for my shipment?" | `delivery` | `delivery_policy.txt` | Dispatched via email/SMS, trackable at NovaMart.com/track |
| 5 | "I placed an order an hour ago, can I cancel it?" | `cancellation` | `cancellation_policy.txt` | Free cancellation within 2 hours from 'My Orders' |
| 6 | "My order has already shipped. Can I still cancel it?" | `cancellation` | `cancellation_policy.txt` | In transit orders cannot be canceled; refuse delivery or return within 30 days |
| 7 | "What payment methods do you accept at checkout?" | `payment` | `payment_policy.txt` | Credit/debit cards, Apple/Google Pay, PayPal, UPI, COD < $100 |
| 8 | "I was charged twice on my credit card for one order. How do I fix this?" | `payment` | `payment_policy.txt` | Report Order ID & references to billing; excess reversed within 24-48h |
| 9 | "How do I reset my forgotten account password?" | `account` | `account_policy.txt` | 'Forgot Password?' link on sign-in screen, reset link valid for 30m |
| 10 | "My account was locked after entering the wrong password. How do I unlock it?" | `account` | `account_policy.txt` | Temporary 15-minute lock after 5 failed attempts; support verification to unlock |
