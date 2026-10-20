# Inbox Copilot evaluation

Model: `qwen3:4b` · Run: 20 Oct 2026 18:15 · Machine: local Ollama

## Public sample set (30 emails)

| Metric | Result |
|---|---|
| Priority exact match | **90%** |
| Priority within ±1 | **93%** |
| Priority mean error | 0.17 levels |
| Important (P4-5) precision / recall / F1 | 93% / 100% / **96%** |
| Category accuracy | **93%** |
| Phishing detected (recall) / false alarms | **100%** / 0 |
| Actions precision / recall | 60% / 69% |
| Wrong (invented) actions | 6 |
| Invalid model outputs (after retry) | 0 |
| Avg / p95 time per email | 7.7s / 12.7s |

<details><summary>Mistakes</summary>

| Email | Expected | Got |
|---|---|---|
| Your order has been shipped | P3 updates | P2 updates |
| Transaction alert | P2 finance | P4 finance |
| [doclens-ai] New comment on issue #12 | P3 updates | P1 updates |
| Your Thursday evening trip with Uber | P2 finance | P2 updates |
| Appointment confirmed | P4 personal | P4 work |

</details>
