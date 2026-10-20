"""Phase 6 tests: metric math and the evaluation loop. No internet, no real model."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import llm  # noqa: E402
from agents.triage import Triage  # noqa: E402
from eval import metrics, run_eval  # noqa: E402


def row(tp, pp, tc, pc, ta=(), pa=(), failed=False):
    return {"id": "x", "subject": "s", "true_priority": tp, "pred_priority": pp,
            "true_category": tc, "pred_category": pc, "true_actions": list(ta),
            "pred_actions": list(pa), "seconds": 2.0, "failed": failed}


def test_priority_and_importance():
    rows = [row(5, 5, "work", "work"), row(4, 3, "finance", "finance"),
            row(1, 2, "promo", "promo"), row(2, None, "updates", None, failed=True)]
    p = metrics.priority_metrics(rows)
    assert p["exact"] == 0.25 and p["within1"] == 0.75 and round(p["mae"], 2) == 0.67
    imp = metrics.importance_metrics(rows)  # truth P4+: rows 0,1 ; predicted P4+: row 0
    assert (imp["tp"], imp["fp"], imp["fn"]) == (1, 0, 1) and imp["recall"] == 0.5


def test_category_phishing_and_actions():
    rows = [row(2, 2, "suspicious", "suspicious"), row(2, 2, "suspicious", "updates"),
            row(3, 3, "updates", "suspicious"),
            row(5, 5, "work", "work", ta=[{"type": "meeting", "date": "2026-10-28"}],
                pa=[{"type": "meeting", "date": "2026-10-28"}, {"type": "task", "date": ""}])]
    cat = metrics.category_metrics(rows)
    assert cat["accuracy"] == 0.5
    assert (cat["phishing"]["tp"], cat["phishing"]["fp"], cat["phishing"]["fn"]) == (1, 1, 1)
    act = metrics.action_metrics(rows)
    assert (act["tp"], act["fp"], act["fn"]) == (1, 1, 0)


def test_sample_set_is_valid():
    emails = run_eval.load_sample()
    assert len(emails) == 30 and len({e["id"] for e in emails}) == 30
    for e in emails:
        assert e["label"]["priority"] in range(1, 6)
        assert e["label"]["category"] in {"personal", "work", "finance", "updates", "promo", "suspicious"}


def test_evaluate_loop_and_report(monkeypatch):
    emails = run_eval.load_sample()[:2]  # interview (P5 meeting) + Swiggy promo
    answers = iter([
        json.dumps({"priority": 5, "category": "work", "summary": "s", "reason": "r"}),
        json.dumps({"actions": [{"type": "meeting", "title": "Attend interview",
                                 "date": "2026-10-28", "time": "11:00", "confidence": 0.9}]}),
        json.dumps({"priority": 1, "category": "promo", "summary": "s", "reason": "r"}),
    ])
    monkeypatch.setattr(llm._client, "chat", lambda **kw: NS(message=NS(content=next(answers))))
    rows = run_eval.evaluate(emails, with_actions=True, progress=lambda m: None)
    report = metrics.render_section("Sample", rows, with_actions=True)
    assert "Priority exact match | **100%**" in report
    assert "Actions precision / recall | 100% / 100%" in report


def test_thumbs_up_becomes_label(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    db.save_email({"id": "e1", "sender": "a", "subject": "b", "date": "c", "snippet": "",
                   "timestamp": 1}, Triage(priority=4, category="work", summary="s", reason="r"))
    db.save_feedback("e1", 1)
    assert db.get_label("e1")["priority"] == 4
    db.save_label("e1", 5, "personal")  # manual label overrides
    assert db.get_labeled_emails()[0]["label_category"] == "personal"


def test_scam_is_never_urgent_and_sender_hint(monkeypatch):
    from agents.signals import sender_kind
    from agents.triage import triage_email
    seen = {}

    def fake_chat(**kw):
        seen["user"] = kw["messages"][1]["content"]
        return NS(message=NS(content=json.dumps(
            {"priority": 5, "category": "suspicious", "summary": "KYC scam", "reason": "urgent"})))

    monkeypatch.setattr(llm._client, "chat", fake_chat)
    result = triage_email("SBI <sbi.kyc@gmail.com>", "URGENT KYC", "Mon", "enter your OTP")
    assert result.priority == 2                      # code rule overrides the model
    assert "Sender type (from the address): person" in seen["user"]
    assert sender_kind("HDFC <alerts@hdfcbank.net>") == "automated"
    assert sender_kind("Rohan <rohan.patil92@gmail.com>") == "person"


def test_phishing_rules_on_sample_set_and_real_mail():
    from agents.signals import phishing_signals
    for e in run_eval.load_sample():
        flagged = bool(phishing_signals(e["sender"], e["body"]))
        assert flagged == (e["label"]["category"] == "suspicious"), e["subject"]
    # real messages that mention OTPs/passwords must NOT be flagged
    assert not phishing_signals("HDFC Bank <alerts@hdfcbank.net>",
                                "Your OTP is 123456. Do not share it with anyone.")
    assert not phishing_signals("Rohan <rohan@gmail.com>", "send me the wifi password pls")


def test_rule_overrides_model_on_scam(monkeypatch):
    from agents.triage import triage_email
    monkeypatch.setattr(llm._client, "chat", lambda **kw: NS(message=NS(content=json.dumps(
        {"priority": 4, "category": "personal", "summary": "KYC request", "reason": "asks"}))))
    r = triage_email("SBI Alerts <sbi.kyc@gmail.com>", "KYC pending",
                     "Mon", "URGENT: enter your OTP and password at [link: sbi-kyc-verify.co]")
    assert (r.category, r.priority) == ("suspicious", 2) and r.reason.startswith("Phishing signs")
