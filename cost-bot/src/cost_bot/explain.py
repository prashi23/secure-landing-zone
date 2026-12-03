"""Turn detected anomalies into a short Slack message with Claude.

Detection is plain statistics (cheap, deterministic, testable). The model only explains:
it gets the numbers and writes what probably caused them and what to check first.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from .anomaly import Anomaly

MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = """\
You are a FinOps assistant. You get AWS services whose daily cost jumped well above their \
recent normal. For each one, in at most two short lines: say how big the jump is in dollars \
and percent, the most common causes for that AWS service, and the first thing to check \
(with the Cost Explorer filter or CLI command that would confirm it). Do not invent facts \
about this account beyond the numbers given; say "likely" or "check". Start with the \
estimated monthly impact if the new level continues (daily delta x 30). Use Slack markdown.
"""


def fallback_text(anomalies: list[Anomaly]) -> str:
    lines = [f"*AWS cost anomalies* ({len(anomalies)})"]
    for a in anomalies:
        pct = f" (+{a.pct_increase:.0f}%)" if a.pct_increase is not None else " (new spend)"
        lines.append(f"- {a.service}: ${a.yesterday:.2f} yesterday vs ${a.baseline_mean:.2f}/day normal{pct}")
    return "\n".join(lines)


def explain(client: Any, anomalies: list[Anomaly], account_label: str = "") -> str:
    payload = [asdict(a) | {"pct_increase": a.pct_increase} for a in anomalies]
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": f"Account: {account_label or 'default'}\n"
                       f"<anomalies>{json.dumps(payload)}</anomalies>"}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except Exception:
        return fallback_text(anomalies)  # an alert without prose beats no alert
    if response.stop_reason == "refusal":
        return fallback_text(anomalies)
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    return text or fallback_text(anomalies)
