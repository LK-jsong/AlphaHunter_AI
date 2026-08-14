from __future__ import annotations

def explain_stock(ticker: str, decisions: list[dict]) -> str:
    if not decisions:
        return f"{ticker}: no material events detected."
    positive = [d for d in decisions if d["signed_score"] > 0]
    negative = [d for d in decisions if d["signed_score"] < 0]
    strongest = sorted(decisions, key=lambda x: abs(x["signed_score"]), reverse=True)[:3]
    lines = [f"{ticker} Event Intelligence"]
    lines.append(f"Positive events: {len(positive)}; negative events: {len(negative)}.")
    for d in strongest:
        direction = "Positive" if d["signed_score"] > 0 else "Negative"
        lines.append(f"- {direction}: {d['event_code']} ({d['signed_score']:.1f}) — {d['explanation']}")
    return "\n".join(lines)
