"""USPTO Open Data Portal: daily trademark applications feed (spec section 4).

Bulk product "Trademark Full Text XML Data (No Images): Daily Applications" (product id
TRTDXFAP by default; override with USPTO_DAILY_PRODUCT). Each daily file is a ZIP holding one
large XML document of <case-file> records. We stream-parse it with iterparse and clear each
element after use, so memory stays flat regardless of file size.
"""
from __future__ import annotations

import logging
import re
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterator

import requests
from lxml import etree

log = logging.getLogger(__name__)

TSDR_LINK = "https://tsdr.uspto.gov/#caseNumber={serial}&caseType=SERIAL_NO&searchType=statusSearch"

# Status codes (USPTO TSDR status code table) used to label the event type.
STATUS_PUBLISHED = {"686"}                      # Published for opposition
STATUS_REGISTERED = {"700", "800"}              # Registered / registered and renewed
STATUS_NEW = {"630", "631", "632", "638", "640", "641"}  # New application stages, pre-examination


@dataclass
class DailyFile:
    file_name: str
    url: str
    file_date: date | None


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    m = re.search(r"(\d{4})-?(\d{2})-?(\d{2})", s.strip())
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def _date_from_filename(name: str) -> date | None:
    # e.g. apc261127.zip (YYMMDD) or apc20261127.zip
    m = re.search(r"(\d{8})", name)
    if m:
        return _parse_date(m.group(1))
    m = re.search(r"(\d{2})(\d{2})(\d{2})", name)
    if m:
        try:
            return date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


class OdpClient:
    def __init__(self, api_key: str, base: str = "https://api.uspto.gov", product: str = "TRTDXFAP", timeout: int = 120):
        self.base = base.rstrip("/")
        self.product = product
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({"X-API-KEY": api_key, "Accept": "application/json"})

    def list_daily_files(self, start: date, end: date) -> list[DailyFile]:
        url = f"{self.base}/api/v1/datasets/products/{self.product}"
        params = {"fileDataFromDate": start.isoformat(), "fileDataToDate": end.isoformat(), "includeFiles": "true"}
        r = self.s.get(url, params=params, timeout=self.timeout)
        r.raise_for_status()
        files = []
        for f in _walk_file_entries(r.json()):
            name = f.get("fileName") or ""
            link = f.get("fileDownloadURI") or f.get("fileDownloadUrl") or f.get("fileDownloadURL")
            if not name or not link or not name.lower().endswith((".zip", ".xml")):
                continue
            fdate = _parse_date(f.get("fileDataToDate") or f.get("fileDataFromDate")) or _date_from_filename(name)
            if fdate and not (start <= fdate <= end):
                continue
            files.append(DailyFile(name, link, fdate))
        uniq = {f.file_name: f for f in files}
        return sorted(uniq.values(), key=lambda f: (f.file_date or date.min, f.file_name))

    def download(self, f: DailyFile) -> str:
        """Download to a temp file (streamed); returns the path."""
        tmp = tempfile.NamedTemporaryFile(prefix="tm_", suffix="_" + f.file_name, delete=False)
        with self.s.get(f.url, stream=True, timeout=self.timeout, allow_redirects=True,
                        headers={"Accept": "*/*"}) as r:
            r.raise_for_status()
            for chunk in r.iter_content(chunk_size=1 << 20):
                tmp.write(chunk)
        tmp.close()
        return tmp.name


def _walk_file_entries(obj: Any) -> Iterator[dict]:
    """The listing nests files under product/file bags; find every dict that names a file."""
    if isinstance(obj, dict):
        if "fileName" in obj and any(k.lower().startswith("filedownload") for k in obj):
            yield obj
        for v in obj.values():
            yield from _walk_file_entries(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_file_entries(v)


# ---------------------------------------------------------------------------- parsing

def _text(el, path: str) -> str | None:
    found = el.find(path)
    if found is None or found.text is None:
        return None
    t = found.text.strip()
    return t or None


def classify_event(status_code: str | None, pub_date: date | None, reg_date: date | None,
                   filing_date: date | None, file_date: date | None) -> str:
    sc = (status_code or "").strip()
    ref = file_date or date.today()
    if sc in STATUS_PUBLISHED or (pub_date and abs((ref - pub_date).days) <= 7):
        return "published"
    if sc in STATUS_REGISTERED and reg_date and (ref - reg_date).days <= 14:
        return "registered"
    if sc in STATUS_NEW or (filing_date and (ref - filing_date).days <= 30):
        return "new_filing"
    return "other"


def parse_case_file(el, file_date: date | None = None) -> dict[str, Any]:
    hdr = el.find("case-file-header")
    hdr = hdr if hdr is not None else el
    serial = _text(el, "serial-number")
    reg_no = _text(el, "registration-number")
    if reg_no and set(reg_no) == {"0"}:
        reg_no = None

    classes: list[str] = []
    for c in el.iterfind("classifications/classification"):
        for tag in ("international-code", "primary-code"):
            for ic in c.iterfind(tag):
                if ic.text and ic.text.strip().isdigit() and int(ic.text) <= 45:
                    classes.append(ic.text.strip().zfill(3))
    goods: list[str] = []
    for st in el.iterfind("case-file-statements/case-file-statement"):
        tc = _text(st, "type-code") or ""
        txt = _text(st, "text")
        if tc.startswith("GS") and txt:
            goods.append(f"[{tc[2:5]}] {txt}")
            if tc[2:5].isdigit():
                classes.append(tc[2:5])
    design_codes = [d.text.strip() for d in el.iterfind("design-searches/design-search/code") if d.text]

    owners = []
    owner_loc = None
    for o in el.iterfind("case-file-owners/case-file-owner"):
        name = _text(o, "party-name")
        if name and name not in owners:
            owners.append(name)
        if owner_loc is None:
            loc = ", ".join(filter(None, [_text(o, "city"), _text(o, "state"), _text(o, "country"),
                                          _text(o, "nationality/country")]))
            owner_loc = loc or None
    corr = el.find("correspondent")
    correspondent = " ".join(filter(None, [_text(corr, f"address-{i}") for i in range(1, 3)])) if corr is not None else None

    events = []
    for ev in el.iterfind("case-file-event-statements/case-file-event-statement"):
        events.append({"code": _text(ev, "code"), "desc": _text(ev, "description-text"), "date": _text(ev, "date")})

    filing_date = _parse_date(_text(hdr, "filing-date"))
    status_date = _parse_date(_text(hdr, "status-date"))
    pub_date = _parse_date(_text(hdr, "published-for-opposition-date"))
    reg_date = _parse_date(_text(hdr, "registration-date"))
    status_code = _text(hdr, "status-code")

    return {
        "serial": serial,
        "reg_no": reg_no,
        "mark_text": _text(hdr, "mark-identification"),
        "filing_date": filing_date,
        "status_code": status_code,
        "status_date": status_date,
        "publication_date": pub_date,
        "registration_date": reg_date,
        "classes": sorted(set(classes)),
        "goods_services": "\n".join(goods) or None,
        "design_codes": design_codes,
        "owner": "; ".join(owners) or None,
        "owner_location": owner_loc,
        "attorney": _text(hdr, "attorney-name"),
        "correspondent": correspondent,
        "mark_drawing_code": _text(hdr, "mark-drawing-code"),
        "transaction_date": _parse_date(_text(el, "transaction-date")),
        "event_type": classify_event(status_code, pub_date, reg_date, filing_date, file_date),
        "recent_events": events[-5:],
        "tsdr_url": TSDR_LINK.format(serial=serial) if serial else None,
    }


def iter_case_files(path: str, file_date: date | None = None) -> Iterator[dict[str, Any]]:
    """Stream <case-file> records from a daily ZIP (or bare XML) file."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".xml"):
                    with zf.open(name) as fh:
                        yield from _iter_xml(fh, file_date)
    else:
        with open(path, "rb") as fh:
            yield from _iter_xml(fh, file_date)


def _iter_xml(fh, file_date: date | None) -> Iterator[dict[str, Any]]:
    ctx = etree.iterparse(fh, events=("end",), tag="case-file", huge_tree=True, recover=True,
                          resolve_entities=False, no_network=True, load_dtd=False)
    for _, el in ctx:
        try:
            yield parse_case_file(el, file_date)
        except Exception as e:  # one malformed record must not sink the file
            log.warning("Failed to parse case-file: %s", e)
        finally:
            el.clear()
            parent = el.getparent()
            if parent is not None:
                while el.getprevious() is not None:
                    del parent[0]


def opposition_deadline(pub_date: date | None) -> date | None:
    """Base 30-day opposition window. Extensions exist; the attorney decides."""
    return pub_date + timedelta(days=30) if pub_date else None
