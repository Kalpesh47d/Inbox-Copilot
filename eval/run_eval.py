"""Measure Inbox Copilot's accuracy and write eval/report.md.

Run from the project folder:
  python -m eval.run_eval                      # public sample set (30 emails, no Gmail needed)
  python -m eval.run_eval --set mine           # your emails labeled in the app (needs Gmail)
  python -m eval.run_eval --set both
  python -m eval.run_eval --model qwen3.5:2b   # compare another model
  python -m eval.run_eval --limit 5            # quick test on 5 emails
"""
import argparse
import csv
import json
import time
from datetime import datetime
from pathlib import Path

import db
import llm
from agents.actions import extract_actions
from agents.triage import triage_email
from eval.metrics import render_section

EVAL_DIR = Path(__file__).resolve().parent
SAMPLE_PATH = EVAL_DIR / "sample_emails.json"
REPORT_PATH = EVAL_DIR / "report.md"


def load_sample() -> list[dict]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def load_mine() -> list[dict]:
    """Your labeled emails from the app; bodies are re-read from Gmail (not stored)."""
    from gmail_client import get_service, read_body

    labeled = db.get_labeled_emails()
    if not labeled:
        return []
    service = get_service()
    emails = []
    for e in labeled:
        emails.append({
            "id": e["id"], "sender": e["sender"], "subject": e["subject"], "date": e["date"],
            "body": read_body(service, e["id"]),
            "label": {"priority": e["label_priority"], "category": e["label_category"]},
            "actions": None,  # not labeled for your own emails
        })
    return emails


def evaluate(emails: list[dict], with_actions: bool, progress=print) -> list[dict]:
    """Run the real agents on each email and record prediction vs. truth."""
    rows = []
    for i, e in enumerate(emails, 1):
        progress(f"[{i}/{len(emails)}] {e['subject'][:60]}")
        start = time.time()
        triage = triage_email(e["sender"], e["subject"], e["date"], e["body"])
        pred_actions = []
        # Same rule as the app: only look for actions in important, non-promo, non-suspicious mail.
        if (with_actions and triage and triage.priority >= db.MIN_PRIORITY_FOR_ACTIONS
                and triage.category not in db.ACTION_CATEGORIES_SKIPPED):
            pred_actions = [{"type": a.type, "date": a.date}
                            for a in extract_actions(e["sender"], e["subject"], e["date"], e["body"])]
        rows.append({
            "id": e["id"], "subject": e["subject"],
            "true_priority": e["label"]["priority"], "true_category": e["label"]["category"],
            "pred_priority": triage.priority if triage else None,
            "pred_category": triage.category if triage else None,
            "true_actions": e.get("actions") or [], "pred_actions": pred_actions,
            "seconds": round(time.time() - start, 2), "failed": triage is None,
        })
    return rows


def save_csv(rows: list[dict], name: str) -> Path:
    path = EVAL_DIR / f"results_{name}.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for r in rows:
            writer.writerow({**r, "true_actions": json.dumps(r["true_actions"]),
                             "pred_actions": json.dumps(r["pred_actions"])})
    return path


def main():
    parser = argparse.ArgumentParser(description="Evaluate Inbox Copilot.")
    parser.add_argument("--set", choices=["sample", "mine", "both"], default="sample")
    parser.add_argument("--model", default=None, help="Ollama model (default: from .env)")
    parser.add_argument("--limit", type=int, default=0, help="only the first N emails")
    parser.add_argument("--no-actions", action="store_true", help="skip action extraction (faster)")
    args = parser.parse_args()

    if args.model:
        llm.DEFAULT_MODEL = args.model
    llm.check_ollama()
    db.init_db()

    sections = []
    sets = ["sample", "mine"] if args.set == "both" else [args.set]
    for name in sets:
        emails = load_sample() if name == "sample" else load_mine()
        if args.limit:
            emails = emails[:args.limit]
        if not emails:
            print(f"\n[{name}] no emails to evaluate"
                  + (" - label some in the app's 🧪 Labels tab first." if name == "mine" else "."))
            continue
        with_actions = name == "sample" and not args.no_actions
        print(f"\nEvaluating {len(emails)} '{name}' emails with {llm.DEFAULT_MODEL}...")
        rows = evaluate(emails, with_actions)
        csv_path = save_csv(rows, name)
        title = "Public sample set" if name == "sample" else "My labeled emails"
        sections.append(render_section(title, rows, with_actions, show_mistakes=name == "sample"))
        print(f"Saved per-email results to {csv_path.name}")

    if not sections:
        return
    header = (f"# Inbox Copilot evaluation\n\nModel: `{llm.DEFAULT_MODEL}` · "
              f"Run: {datetime.now():%d %b %Y %H:%M} · Machine: local Ollama\n\n")
    text = header + "\n".join(sections)
    REPORT_PATH.write_text(text, encoding="utf-8")  # latest run (shown in the app)
    model_report = EVAL_DIR / f"report_{llm.DEFAULT_MODEL.replace(':', '-').replace('/', '-')}.md"
    model_report.write_text(text, encoding="utf-8")  # one file per model, for comparing
    print("\n" + text)
    print(f"Report saved to {REPORT_PATH.name} and {model_report.name}")


if __name__ == "__main__":
    main()
