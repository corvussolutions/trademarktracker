"""Our own registrations: TSDR status check and maintenance deadlines (spec section 5b)."""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

import requests
from lxml import etree

log = logging.getLogger(__name__)


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    raise ValueError(d)


@dataclass
class Deadlines:
    sec8_opens: date
    sec8_closes: date
    sec8_grace_ends: date
    renewal_opens: date
    renewal_closes: date


def maintenance_deadlines(registered_on: date) -> Deadlines:
    """Section 8 declaration: between years 5 and 6 (6-month grace). Section 8+9: years 9-10."""
    return Deadlines(
        sec8_opens=add_years(registered_on, 5),
        sec8_closes=add_years(registered_on, 6),
        sec8_grace_ends=add_months(add_years(registered_on, 6), 6),
        renewal_opens=add_years(registered_on, 9),
        renewal_closes=add_years(registered_on, 10),
    )


def maintenance_reminders(marks: dict[str, dict], today: date) -> list[str]:
    """Reminder when a window has opened in the last 7 days, or monthly (first run of month) while open."""
    out = []
    for m in marks.values():
        reg = m.get("registered_on")
        if not reg:
            continue
        d = maintenance_deadlines(reg)
        windows = [
            ("Section 8 declaration", d.sec8_opens, d.sec8_grace_ends, d.sec8_closes),
            ("Section 8 + 9 renewal", d.renewal_opens, add_months(d.renewal_closes, 6), d.renewal_closes),
        ]
        for label, opens, hard_end, due in windows:
            if opens <= today <= hard_end:
                just_opened = (today - opens).days < 7
                if just_opened or today.day <= 7:
                    grace = " (IN GRACE PERIOD, surcharge applies)" if today > due else ""
                    out.append(f"{m['display_name']} (Reg. {m['reg_no']}): {label} window open "
                               f"{opens} to {due}, final deadline {hard_end}{grace}. Missing it cancels the registration.")
    return out


def next_deadline(marks: dict[str, dict], today: date) -> str:
    best: tuple[date, str] | None = None
    for m in marks.values():
        reg = m.get("registered_on")
        if not reg:
            continue
        d = maintenance_deadlines(reg)
        for label, when in (("Sec. 8 window opens", d.sec8_opens), ("Sec. 8 due", d.sec8_closes),
                            ("Sec. 8+9 window opens", d.renewal_opens), ("Sec. 8+9 due", d.renewal_closes)):
            if when >= today and (best is None or when < best[0]):
                best = (when, f"{label} {when} ({m['display_name']})")
    return best[1] if best else "none"


# ---------------------------------------------------------------------------- TSDR status

def _local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _first(root, *names: str) -> str | None:
    for el in root.iter():
        if _local(el) in names and el.text and el.text.strip():
            return el.text.strip()
    return None


def fetch_status(reg_no: str, api_key: str, base: str = "https://tsdrapi.uspto.gov", timeout: int = 60) -> dict[str, Any]:
    url = f"{base.rstrip('/')}/ts/cd/casestatus/rn{reg_no}/info"
    r = requests.get(url, headers={"USPTO-API-KEY": api_key, "Accept": "application/xml"}, timeout=timeout)
    r.raise_for_status()
    root = etree.fromstring(r.content, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    events = [el for el in root.iter() if _local(el) == "MarkEvent"]
    parsed = [{_local(c): c.text.strip() for c in ev.iter() if c is not ev and c.text and c.text.strip()}
              for ev in events]
    # Order in the feed is not guaranteed; take the most recent by date.
    last_event = max(parsed, key=lambda e: e.get("MarkEventDate", ""), default=None)
    status = {
        "status_code": _first(root, "MarkCurrentStatusCode", "NationalStatusCode"),
        "status_text": _first(root, "MarkCurrentStatusExternalDescriptionText", "NationalStatusExternalDescriptionText"),
        "status_date": _first(root, "MarkCurrentStatusDate", "NationalStatusDate"),
        "event_count": len(events),
        "last_event": last_event,
        "owner": _first(root, "EntityName", "OrganizationStandardName"),
    }
    fp_src = "|".join(str(status[k]) for k in ("status_code", "status_date", "event_count", "owner"))
    status["fingerprint"] = hashlib.sha256(fp_src.encode()).hexdigest()[:16]
    return status
