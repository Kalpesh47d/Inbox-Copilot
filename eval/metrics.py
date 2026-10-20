"""Pure metric functions (no AI, no Gmail) so they are easy to test and explain.

Each result row looks like:
{"id", "subject", "true_priority", "pred_priority", "true_category", "pred_category",
 "true_actions": [{"type","date"}], "pred_actions": [{"type","date"}], "seconds", "failed"}
"""
from collections import Counter

IMPORTANT = 4  # "needs you" = priority 4 or 5


def _safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def prf(tp: int, fp: int, fn: int) -> dict:
    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)
    return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn}


def priority_metrics(rows: list[dict]) -> dict:
    """Exact match, within-1 match, mean absolute error. Failed rows count as wrong."""
    n = len(rows)
    exact = sum(r["pred_priority"] == r["true_priority"] for r in rows)
    within1 = sum(r["pred_priority"] is not None and abs(r["pred_priority"] - r["true_priority"]) <= 1
                  for r in rows)
    errors = [abs(r["pred_priority"] - r["true_priority"]) for r in rows if r["pred_priority"] is not None]
    return {"n": n, "exact": _safe_div(exact, n), "within1": _safe_div(within1, n),
            "mae": _safe_div(sum(errors), len(errors))}


def importance_metrics(rows: list[dict], threshold: int = IMPORTANT) -> dict:
    """Binary view: did it flag the emails that really need you (P4-5)?"""
    tp = fp = fn = tn = 0
    for r in rows:
        truth = r["true_priority"] >= threshold
        pred = (r["pred_priority"] or 0) >= threshold
        tp += truth and pred
        fp += (not truth) and pred
        fn += truth and not pred
        tn += (not truth) and not pred
    return {**prf(tp, fp, fn), "tn": tn}


def category_metrics(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(r["pred_category"] == r["true_category"] for r in rows)
    confusion = Counter((r["true_category"], r["pred_category"] or "FAILED") for r in rows)
    sus_tp = sum(r["true_category"] == "suspicious" and r["pred_category"] == "suspicious" for r in rows)
    sus_fp = sum(r["true_category"] != "suspicious" and r["pred_category"] == "suspicious" for r in rows)
    sus_fn = sum(r["true_category"] == "suspicious" and r["pred_category"] != "suspicious" for r in rows)
    return {"accuracy": _safe_div(correct, n), "confusion": confusion,
            "phishing": prf(sus_tp, sus_fp, sus_fn)}


def action_metrics(rows: list[dict]) -> dict:
    """An action matches if the TYPE matches and the DATE matches (both may be empty).

    fp = actions the agent invented that weren't expected ("wrong actions").
    """
    tp = fp = fn = 0
    for r in rows:
        expected = [(a["type"], a.get("date", "")) for a in r.get("true_actions", [])]
        for a in r.get("pred_actions", []):
            key = (a["type"], a.get("date", ""))
            if key in expected:
                expected.remove(key)
                tp += 1
            else:
                fp += 1
        fn += len(expected)
    return prf(tp, fp, fn)


def latency_metrics(rows: list[dict]) -> dict:
    times = sorted(r["seconds"] for r in rows)
    if not times:
        return {"avg": 0.0, "p95": 0.0, "total": 0.0}
    p95 = times[min(len(times) - 1, int(round(0.95 * (len(times) - 1))))]
    return {"avg": sum(times) / len(times), "p95": p95, "total": sum(times)}


def pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def render_section(title: str, rows: list[dict], with_actions: bool,
                   show_mistakes: bool = True) -> str:
    """Markdown report for one test set. show_mistakes=False keeps private subjects out."""
    pr, imp, cat, lat = (priority_metrics(rows), importance_metrics(rows),
                         category_metrics(rows), latency_metrics(rows))
    failed = sum(r["failed"] for r in rows)
    lines = [
        f"## {title} ({pr['n']} emails)",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Priority exact match | **{pct(pr['exact'])}** |",
        f"| Priority within ±1 | **{pct(pr['within1'])}** |",
        f"| Priority mean error | {pr['mae']:.2f} levels |",
        f"| Important (P4-5) precision / recall / F1 | {pct(imp['precision'])} / {pct(imp['recall'])} / **{pct(imp['f1'])}** |",
        f"| Category accuracy | **{pct(cat['accuracy'])}** |",
    ]
    if cat["phishing"]["tp"] + cat["phishing"]["fn"]:
        ph = cat["phishing"]
        lines.append(f"| Phishing detected (recall) / false alarms | **{pct(ph['recall'])}** / {ph['fp']} |")
    if with_actions:
        act = action_metrics(rows)
        lines.append(f"| Actions precision / recall | {pct(act['precision'])} / {pct(act['recall'])} |")
        lines.append(f"| Wrong (invented) actions | {act['fp']} |")
    lines += [
        f"| Invalid model outputs (after retry) | {failed} |",
        f"| Avg / p95 time per email | {lat['avg']:.1f}s / {lat['p95']:.1f}s |",
        "",
    ]
    mistakes = [r for r in rows if r["pred_priority"] != r["true_priority"]
                or r["pred_category"] != r["true_category"]]
    if mistakes and show_mistakes:
        lines += ["<details><summary>Mistakes</summary>", "",
                  "| Email | Expected | Got |", "|---|---|---|"]
        for r in mistakes:
            got = "FAILED" if r["failed"] else f"P{r['pred_priority']} {r['pred_category']}"
            lines.append(f"| {r['subject'][:50]} | P{r['true_priority']} {r['true_category']} | {got} |")
        lines += ["", "</details>", ""]
    return "\n".join(lines)
