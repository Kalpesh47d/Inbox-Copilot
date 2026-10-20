# 📬 Inbox Copilot

**A multi-agent Gmail assistant that runs on a local LLM. It ranks your email, turns it into calendar events, and drafts replies in your style. Nothing happens until you approve it.**

Runs entirely on a laptop GPU (GTX 1650, 4 GB) with `qwen3:4b` via [Ollama](https://ollama.com). No email content is sent to a cloud AI.

![Demo](docs/demo.gif)

---

## Results

Measured on a 30-email benchmark ([`eval/sample_emails.json`](eval/sample_emails.json)) with realistic Indian-context mail: interviews, bank and utility bills, recruiters, family and friends, promos, and 4 phishing scams.

| Metric | Baseline | Final |
|---|---|---|
| Priority exact match | 33% | **90%** |
| Priority within ±1 level | 70% | **93%** |
| "Needs you" (P4–5) F1 | 62% | **96%** (100% recall) |
| Category accuracy | 80% | **93%** |
| Phishing caught / false alarms | 100% / 0 | **100% / 0** |
| Invalid model outputs | 0 | **0** |
| Time per email (GTX 1650) | 9.0 s | **7.7 s** |

**How the gains came from error analysis:**

1. **Baseline.** The evaluation showed two failure patterns. Scams ranked P5, because they shout "URGENT". Short emails from real people ranked P1–P2.
2. **Better prompt.** Ordered priority rules, six worked examples that are different from the test set, and a sender-type hint computed in Python. Priority accuracy rose to 80%, but **phishing recall dropped to 50%**. Scams sent from Gmail addresses now looked like "a real person asking something".
3. **Rule-based phishing detector.** It runs before the model, so prompt changes can't break it. It needs an ask for a password, OTP or card details plus a second sign: a free-mail sender posing as a company, a look-alike domain, a "verify/login" link, or urgency pressure. Phishing recall went back to 100%, and priority accuracy rose to 90%.

> ⚠️ Honest caveat: the prompt was tuned on this same benchmark, so real-world accuracy will be somewhat lower. `python -m eval.run_eval --set mine` scores the system on your own labelled emails, which it has never seen.

---

## What it does

| | Feature | How |
|---|---|---|
| 📥 | **Triage** | Every email gets a priority (P1–P5), a category, a summary in plain words and a reason |
| ⚡ | **Actions** | Finds meetings, deadlines and to-dos. Approved meetings become Google Calendar events; deadlines become all-day events with a reminder the day before |
| ✍️ | **Replies** | Learns your greeting, sign-off and tone from your sent mail, drafts a reply, and saves it as a **Gmail draft** in the same conversation |
| 🛡️ | **Phishing guard** | Rule-based check plus model check. Scams are pinned to low priority and never produce actions |
| 🧪 | **Evaluation** | Benchmark set, an in-app labelling tool, and a per-model report (`eval/report.md`) |
| 👍 | **Feedback** | 👍/👎 on every email. A 👍 becomes a label for evaluation |

---

## Architecture

```mermaid
flowchart LR
    G[(Gmail<br/>read-only)] --> F[Fetch + clean<br/>HTML → text]
    F --> P{Phishing rules<br/>Python}
    P --> T[Triage agent<br/>priority · category · summary]
    T -->|P3+ and not promo/scam| A[Action agent<br/>meetings · deadlines · tasks]
    T --> DB[(SQLite)]
    A --> DB
    DB --> UI[Streamlit app]
    UI -->|you click Approve| C[(Google Calendar)]
    UI -->|you click Draft reply| R[Reply agent<br/>+ style agent]
    R -->|you click Save| D[(Gmail Drafts)]
    LLM[[qwen3:4b on Ollama<br/>local GPU]] -.-> T & A & R
```

**Design choices:**

- **Python controls the flow; the LLM does one small job per call.** A 4B model is reliable at "classify this one email", not at planning long chains of steps.
- **Every LLM call returns JSON validated by Pydantic** (Ollama `format=<schema>`, temperature 0). Common small-model mistakes are fixed rather than rejected: `<think>` tags, code fences, `"Security"` instead of an allowed category, `"4"` as a string. If an answer is still invalid, the call retries once; after that the email is skipped and retried on the next run. Never silently.
- **Rules where rules are better.** Phishing detection and "scams are never urgent" live in code, not in the prompt.
- **Fits a 4 GB GPU.** The model reads at most 4,096 tokens at a time (`num_ctx`), so it stays fully on the GPU; 8,192 spilled into normal RAM and was about 5× slower. Bodies are cleaned and truncated to 2,000 characters, and the model is kept loaded between emails.

## Safety

- **Human in the loop:** nothing is written to Calendar or Gmail without a click.
- **It never sends email.** It only calls `drafts.create()`; you press Send in Gmail yourself.
- **Least-privilege access:** `gmail.readonly`, `calendar.events`, `gmail.compose` (drafts only). No Tasks API, no billing needed.
- **Email is treated as untrusted input:** it's wrapped in `<email>` tags, the model is told never to follow instructions inside it, and suspicious mail is never sent to the action agent.
- **Private by default:** the LLM runs locally, and `.env`, `credentials.json`, `token.json`, `*.db` and private eval results are git-ignored.

---

## Quick start (Windows)

**Prerequisites:** Python 3.11+, [Ollama](https://ollama.com), and a Google Cloud project with the **Gmail API** and **Google Calendar API** enabled. Download its OAuth client as `credentials.json`.

```powershell
git clone https://github.com/<your-username>/inbox-copilot.git
cd inbox-copilot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
ollama pull qwen3:4b
copy .env.example .env        # then set GMAIL_ADDRESS and USER_NAME
```

```powershell
pytest -q                     # 19 tests, no internet needed
python triage_run.py          # first run opens Google sign-in
streamlit run app.py          # open the app
```

## Evaluate

```powershell
python -m eval.run_eval                                # 30-email benchmark (no Gmail needed)
python -m eval.run_eval --model qwen3.5:2b --no-actions # compare models
python -m eval.run_eval --set mine                     # your emails labelled in the 🧪 tab
```

Every run writes `eval/report.md` plus a separate `eval/report_<model>.md`, so runs of different models can be compared side by side.

**Model comparison, original prompt:** `qwen3.5:2b` ranked priorities better (47% vs 33% exact) and faster (5.1 s vs 9.0 s). `qwen3:4b` was better at categories (80% vs 70%) and raised no false phishing alarms. Bigger isn't automatically better; measure it.

---

## Project structure

```
agents/
  triage.py      priority, category, summary (+ scam rule)
  actions.py     meetings, deadlines, tasks with date/time repair
  reply.py       reply drafts in your style
  style.py       learns your style from sent mail
  signals.py     rule-based hints: sender type, phishing signs
eval/
  sample_emails.json   30 labelled benchmark emails
  metrics.py           accuracy, precision/recall/F1, latency
  run_eval.py          runs the agents and writes the report
app.py           Streamlit UI (Inbox, Actions, Replies, History, Labels)
triage_run.py    fetch → triage → actions pipeline
llm.py           one validated call_llm() helper for all agents
gmail_client.py  Gmail read, threading, drafts
calendar_client.py, google_auth.py, db.py, replies.py, config.py
tests/           19 pytest tests with a mocked LLM and mocked Gmail
check_mail.py    debug helper: where did that email go?
```

## Limitations and next steps

- **Action extraction is the weakest part** (60% precision / 69% recall, with 6 made-up actions on the benchmark). Next: few-shot examples and a validation pass that checks every date appears in the email.
- **Learn priorities from 👍/👎 feedback**, for example by adjusting the score for each sender.
- **Daily Telegram brief**, and an **MCP server** that exposes the Gmail tools to any AI client.
- **A larger benchmark**, so the scores have narrower error bars. Run-to-run noise is about ±5 points.

## Tech stack

Python · Ollama (qwen3:4b) · Pydantic · Streamlit · SQLite · Gmail API · Google Calendar API · OAuth 2.0 · pytest

---

Built by **Kalpesh** · B.Tech CSE (AI/ML) · PG-DBDA, C-DAC · [LinkedIn](https://www.linkedin.com/in/<your-profile>) · [GitHub](https://github.com/<your-username>)
