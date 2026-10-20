# Inbox Copilot evaluation

Model: `qwen3:4b` · Run: 20 Oct 2026 17:35 · Machine: local Ollama

## Public sample set (30 emails)

| Metric | Result |
|---|---|
| Priority exact match | **33%** |
| Priority within ±1 | **70%** |
| Priority mean error | 1.17 levels |
| Important (P4-5) precision / recall / F1 | 62% / 62% / **62%** |
| Category accuracy | **80%** |
| Phishing detected (recall) / false alarms | **100%** / 0 |
| Actions precision / recall | 62% / 62% |
| Wrong (invented) actions | 5 |
| Invalid model outputs (after retry) | 0 |
| Avg / p95 time per email | 9.0s / 17.1s |

<details><summary>Mistakes</summary>

| Email | Expected | Got |
|---|---|---|
| Interview scheduled: Data Analyst | P5 work | P4 work |
| 50% OFF tonight only! | P1 promo | P2 promo |
| URGENT: KYC pending, account will be blocked | P2 suspicious | P5 suspicious |
| Re: Recommendation letter | P4 personal | P4 work |
| 12 new jobs for Data Engineer in Pune | P2 updates | P1 promo |
| Dinner on Saturday? | P4 personal | P1 personal |
| Stories for you: Python, AI, data | P2 updates | P1 promo |
| Congratulations! You won Rs 25,00,000 | P2 suspicious | P5 suspicious |
| Weekly report | P4 work | P2 work |
| Free delivery all weekend | P1 promo | P2 promo |
| Transaction alert | P2 finance | P4 finance |
| Campus drive: Accenture registration | P4 work | P3 updates |
| [doclens-ai] New comment on issue #12 | P3 updates | P1 updates |
| Payment failed: update your card | P2 suspicious | P5 suspicious |
| Call me | P4 personal | P1 personal |
| Your Thursday evening trip with Uber | P2 finance | P1 finance |
| Get Rs 100 cashback on recharge | P1 promo | P2 promo |
| Appointment confirmed | P4 personal | P3 updates |
| We've updated our Terms of Use | P2 updates | P1 promo |
| Action required: verify salary slip | P2 suspicious | P5 suspicious |
| Your order was delivered | P2 updates | P1 updates |

</details>
