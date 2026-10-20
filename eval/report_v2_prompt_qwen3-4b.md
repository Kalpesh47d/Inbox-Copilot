# Inbox Copilot evaluation

Model: `qwen3:4b` · Run: 20 Oct 2026 18:05 · Machine: local Ollama

## Public sample set (30 emails)

| Metric | Result |
|---|---|
| Priority exact match | **80%** |
| Priority within ±1 | **87%** |
| Priority mean error | 0.33 levels |
| Important (P4-5) precision / recall / F1 | 81% / 100% / **90%** |
| Category accuracy | **87%** |
| Phishing detected (recall) / false alarms | **50%** / 0 |
| Actions precision / recall | 53% / 69% |
| Wrong (invented) actions | 8 |
| Invalid model outputs (after retry) | 0 |
| Avg / p95 time per email | 8.3s / 14.2s |

<details><summary>Mistakes</summary>

| Email | Expected | Got |
|---|---|---|
| Interview scheduled: Data Analyst | P5 work | P4 work |
| Your order has been shipped | P3 updates | P2 updates |
| Transaction alert | P2 finance | P4 finance |
| [doclens-ai] New comment on issue #12 | P3 updates | P1 updates |
| Payment failed: update your card | P2 suspicious | P4 finance |
| Your Thursday evening trip with Uber | P2 finance | P2 updates |
| Appointment confirmed | P4 personal | P4 work |
| Action required: verify salary slip | P2 suspicious | P4 work |

</details>
