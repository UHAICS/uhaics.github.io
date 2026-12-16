"""Weekly digest: "This week in computing & AI at UH", as HTML (email / web), plain text,
Slack and Microsoft Teams messages.

Written to docs/data/digest.html on every run (no timestamps, so it only changes when the week's
events do), and sent by `python -m aggregator digest --send` from a Monday cron job to whatever
channels are configured in the environment (see send()).
"""

from __future__ import annotations

import html
import json
import logging
import os
import smtplib
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage

from .model import TZ, Event

log = logging.getLogger(__name__)


@dataclass
class Digest:
    subject: str
    week_label: str
    days: list[tuple[str, list[Event]]]  # ("Monday, January 25", events)
    later: int  # upcoming events after this week
    site_url: str

    @property
    def count(self) -> int:
        return sum(len(evs) for _, evs in self.days)


def build(events: list[Event], now: datetime, site_url: str = "") -> Digest:
    """Events from now until the end of this week (Monday–Sunday)."""
    now = now.astimezone(TZ)
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    week_end = monday + timedelta(days=7)
    soon = sorted((e for e in events if now - timedelta(hours=1) <= (e.end or e.start) and e.start < week_end),
                  key=lambda e: (e.start, e.title))
    days: dict[str, list[Event]] = {}
    for e in soon:
        days.setdefault(f"{e.start:%A, %B} {e.start.day}", []).append(e)
    sunday = week_end - timedelta(days=1)
    label = f"{monday:%B} {monday.day}–" + (f"{sunday.day}" if sunday.month == monday.month else f"{sunday:%B} {sunday.day}")
    return Digest(
        subject=f"This week in computing & AI at UH ({label})",
        week_label=label,
        days=list(days.items()),
        later=sum(1 for e in events if e.start >= week_end),
        site_url=site_url,
    )


def _more(n: int) -> str:
    return f"{n} more event{'s' if n != 1 else ''} coming up"


def _when(e: Event) -> str:
    if e.all_day:
        return "All day"
    t = lambda d: f"{d:%I:%M %p}".lstrip("0").replace(":00 ", " ")
    return t(e.start) + (f"–{t(e.end)}" if e.end and e.end.date() == e.start.date() else "")


def _who(e: Event) -> str:
    return e.speaker + (f" · {e.affiliation}" if e.affiliation else "") if e.speaker else ""


def _where(e: Event) -> str:
    return " · ".join(x for x in (e.unit, e.location) if x)


def to_html(d: Digest) -> str:
    esc = html.escape
    rows = []
    for day, evs in d.days:
        rows.append(f'<h2 style="font-size:16px;margin:24px 0 8px;border-bottom:1px solid #ddd;padding-bottom:4px">{esc(day)}</h2>')
        for e in evs:
            title = f'<a href="{esc(e.url)}" style="color:#111;font-weight:600">{esc(e.title)}</a>' if e.url else f"<b>{esc(e.title)}</b>"
            parts = [f'<div style="color:#b5121b;font-size:13px">{esc(_when(e))}</div>', f"<div>{title}</div>"]
            if _who(e):
                parts.append(f'<div style="font-size:14px">{esc(_who(e))}</div>')
            parts.append(f'<div style="color:#666;font-size:13px">{esc(_where(e))}</div>')
            if e.summary:
                parts.append(f'<div style="font-size:14px;margin-top:2px">{esc(e.summary)}</div>')
            rows.append(f'<div style="margin:0 0 14px">{"".join(parts)}</div>')
    if not d.days:
        rows.append("<p>No computing or AI events are listed for the rest of this week.</p>")
    more = (f'<p style="margin-top:24px">{_more(d.later)}: '
            f'<a href="{esc(d.site_url)}">see the full listing</a>, or subscribe to the calendar there.</p>'
            if d.site_url else "")
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc(d.subject)}</title></head>"
        '<body style="margin:0;padding:24px;font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;'
        'line-height:1.4;color:#111;max-width:680px">'
        f'<h1 style="font-size:20px;margin:0 0 4px">This week in computing &amp; AI at UH</h1>'
        f'<div style="color:#666">{esc(d.week_label)} · {d.count} event{"s" if d.count != 1 else ""}</div>'
        + "".join(rows) + more + "</body></html>\n"
    )


def to_text(d: Digest) -> str:
    out = [d.subject, ""]
    for day, evs in d.days:
        out += [day.upper(), ""]
        for e in evs:
            out.append(f"{_when(e)}  {e.title}")
            out += [f"    {x}" for x in (_who(e), _where(e), e.summary, e.url) if x]
            out.append("")
    if not d.days:
        out.append("No computing or AI events are listed for the rest of this week.")
    if d.site_url:
        out += ["", f"{_more(d.later)}: {d.site_url}"]
    return "\n".join(out) + "\n"


def to_slack(d: Digest) -> dict:
    lines = [f"*{d.subject}*"]
    for day, evs in d.days:
        lines.append(f"\n*{day}*")
        for e in evs:
            title = f"<{e.url}|{e.title}>" if e.url else e.title
            extra = " — ".join(x for x in (_who(e), _where(e)) if x)
            lines.append(f"• {_when(e)}: {title}" + (f"\n    {extra}" if extra else ""))
    if d.site_url:
        lines.append(f"\n{_more(d.later)}: {d.site_url}")
    return {"text": "\n".join(lines)}


def to_teams(d: Digest) -> dict:
    """Adaptive Card for a Teams "Workflows" incoming webhook."""
    body = [{"type": "TextBlock", "text": d.subject, "weight": "Bolder", "size": "Medium", "wrap": True}]
    for day, evs in d.days:
        body.append({"type": "TextBlock", "text": day, "weight": "Bolder", "spacing": "Medium", "wrap": True})
        for e in evs:
            title = f"[{e.title}]({e.url})" if e.url else e.title
            extra = " — ".join(x for x in (_who(e), _where(e)) if x)
            body.append({"type": "TextBlock", "wrap": True, "spacing": "Small",
                         "text": f"**{_when(e)}** {title}" + (f"  \n{extra}" if extra else "")})
    if d.site_url:
        body.append({"type": "TextBlock", "wrap": True, "spacing": "Medium",
                     "text": f"{_more(d.later)}: [full listing]({d.site_url})"})
    card = {"type": "AdaptiveCard", "version": "1.4",
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "body": body}
    return {"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


def _post(url: str, payload: dict) -> None:
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()


def send(d: Digest, env=os.environ) -> list[str]:
    """Send to every channel configured in the environment; returns the channels used.

    DIGEST_SLACK_WEBHOOK   Slack incoming-webhook URL
    DIGEST_TEAMS_WEBHOOK   Teams "Workflows" webhook URL ("Post to a channel when a webhook request is received")
    DIGEST_SMTP_HOST, DIGEST_SMTP_PORT (587), DIGEST_SMTP_USER, DIGEST_SMTP_PASSWORD,
    DIGEST_FROM, DIGEST_TO (comma-separated; sent as Bcc)
    """
    sent = []
    if env.get("DIGEST_SLACK_WEBHOOK"):
        _post(env["DIGEST_SLACK_WEBHOOK"], to_slack(d))
        sent.append("slack")
    if env.get("DIGEST_TEAMS_WEBHOOK"):
        _post(env["DIGEST_TEAMS_WEBHOOK"], to_teams(d))
        sent.append("teams")
    if env.get("DIGEST_SMTP_HOST") and env.get("DIGEST_TO"):
        msg = EmailMessage()
        msg["Subject"], msg["From"] = d.subject, env.get("DIGEST_FROM") or env.get("DIGEST_SMTP_USER", "")
        msg["To"] = msg["From"]
        msg["Bcc"] = env["DIGEST_TO"]
        msg.set_content(to_text(d))
        msg.add_alternative(to_html(d), subtype="html")
        with smtplib.SMTP(env["DIGEST_SMTP_HOST"], int(env.get("DIGEST_SMTP_PORT", "587")), timeout=60) as s:
            s.starttls()
            if env.get("DIGEST_SMTP_USER"):
                s.login(env["DIGEST_SMTP_USER"], env.get("DIGEST_SMTP_PASSWORD", ""))
            s.send_message(msg)
        sent.append("email")
    return sent
