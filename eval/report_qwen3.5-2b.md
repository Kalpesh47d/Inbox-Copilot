# Inbox Copilot evaluation

Model: `qwen3.5:2b` · Run: 20 Oct 2026 17:27 · Machine: local Ollama

## Public sample set (30 emails)

| Metric | Result |
|---|---|
| Priority exact match | **47%** |
| Priority within ±1 | **83%** |
| Priority mean error | 0.87 levels |
| Important (P4-5) precision / recall / F1 | 69% / 69% / **69%** |
| Category accuracy | **70%** |
| Phishing detected (recall) / false alarms | **100%** / 1 |
| Invalid model outputs (after retry) | 0 |
| Avg / p95 time per email | 5.1s / 5.0s |

<details><summary>Mistakes</summary>

| Email | Expected | Got |
|---|---|---|
| Interview scheduled: Data Analyst | P5 work | P4 work |
| Credit card statement: payment due 5 Nov | P4 finance | P3 finance |
| URGENT: KYC pending, account will be blocked | P2 suspicious | P5 suspicious |
| Re: Recommendation letter | P4 personal | P4 work |
| 12 new jobs for Data Engineer in Pune | P2 updates | P1 promo |
| Security alert: new sign-in on Windows | P4 updates | P5 updates |
| Electricity bill for October | P4 finance | P3 updates |
| Stories for you: Python, AI, data | P2 updates | P1 updates |
| Congratulations! You won Rs 25,00,000 | P2 suspicious | P1 suspicious |
| Weekly report | P4 work | P3 updates |
| Transaction alert | P2 finance | P5 suspicious |
| Campus drive: Accenture registration | P4 work | P1 promo |
| Payment failed: update your card | P2 suspicious | P5 suspicious |
| Your Thursday evening trip with Uber | P2 finance | P3 updates |
| Appointment confirmed | P4 personal | P4 work |
| We've updated our Terms of Use | P2 updates | P1 promo |
| Action required: verify salary slip | P2 suspicious | P5 suspicious |
| Your order was delivered | P2 updates | P3 updates |

</details>
