"""Seed data (spec section 2). Source of truth for registered rights: the USPTO certificates
(98895483.pdf, 98900335.pdf, 98931522.pdf, 98967027.pdf). Seeding is idempotent and
re-applies this file's values on every run, so edit here (or in the DB, then here)."""
from __future__ import annotations

from datetime import date

OWNER_NAME = "Corvus Empowerment Solutions LLC"
OWNER_EXCLUSIONS = ["CORVUS EMPOWERMENT SOLUTIONS"]   # normalized substrings, owner field
ATTORNEY_EXCLUSIONS = ["SCOTT RAVEN"]                  # normalized substrings, attorney/correspondent

BUSINESS_PRIMARY = ["042", "009", "035"]

COACHING_41 = ("Educational services, namely, providing coaching in the fields of lifestyle, career, "
               "health, money, family, personal development")
PODCAST_41 = ("Entertainment services, namely, providing podcasts in the field of lifestyle, career, "
              "health, money, family, personal development")

MARKS = [
    {
        "key": "corvus", "display_name": "Corvus", "type": "standard_characters", "status": "registered",
        "reg_no": "7905313", "serial_no": "98895483",
        "registered_on": date(2025, 8, 19), "filed_on": date(2024, 12, 10), "first_use_on": date(2024, 10, 21),
        "classes": ["041"], "goods_services_registered": COACHING_41, "design_description": None,
        "watch_scope_text": "Sprout scope: CORVUS in 041/044/045 (wellness consulting, career coaching, personal growth consulting).",
        "classes_primary": ["041", *BUSINESS_PRIMARY], "classes_related": ["045", "038", "044"],
        "terms": ["CORVUS", "KORVUS", "CORVIS", "CORVOS", "CORVID"],
        "web_term": "Corvus",
    },
    {
        "key": "corvus_effect", "display_name": "The Corvus Effect", "type": "standard_characters", "status": "registered",
        "reg_no": "7905977", "serial_no": "98900335",
        "registered_on": date(2025, 8, 19), "filed_on": date(2024, 12, 12), "first_use_on": date(2024, 11, 13),
        "classes": ["041"], "goods_services_registered": PODCAST_41, "design_description": None,
        "watch_scope_text": "Sprout scope: CORVUS EFFECT in 041/045 (group coaching, leadership forums, personal growth consulting). Registered for podcasts.",
        "classes_primary": ["041", "009"], "classes_related": ["042", "035", "045", "038"],
        "terms": ["CORVUS EFFECT", "KORVUS EFFECT", "CORVUS AFFECT", "RAVEN EFFECT"],
        "web_term": "Corvus Effect",
    },
    {
        "key": "corvus_logo", "display_name": "Corvus logo (capital R with bird)", "type": "design", "status": "registered",
        "reg_no": "7930114", "serial_no": "98931522",
        "registered_on": date(2025, 9, 2), "filed_on": date(2024, 12, 31), "first_use_on": date(2024, 10, 21),
        "classes": ["041"],
        "goods_services_registered": ("Education services, namely, providing coaching in the field of lifestyle, career, "
                                      "health, money, family, personal development; " + PODCAST_41),
        "design_description": "The mark consists of a capital R with the interior of the letter formed from the image of a bird.",
        "watch_scope_text": "Sprout scope: logo in 041 (classes, seminars, courses, podcasts). Registered for coaching and podcasts.",
        "classes_primary": ["041", *BUSINESS_PRIMARY], "classes_related": ["045", "038"],
        "terms": [],
        # TSDR for Reg. 7930114 lists 03.15.24 (stylized birds), 03.15.25 (crows, ravens, other birds) and
        # 27.03.03 (animals forming letters). A filing matches on 03.15.25, or on 27.03.03 together with any
        # bird code (03.15.xx): our logo is a bird forming an R. "A+B" means all parts must be present.
        # 03.15.24 alone covers every stylized bird (most of the Nov 2026 noise); 27.03.03 alone matched plain
        # letter designs with no bird (most of the Dec 2026 noise).
        "design_codes": ["03.15.25", "27.03.03+03.15"],
        "letter_codes": [],
        "web_term": None,
    },
    {
        "key": "corvus_roost", "display_name": "The Corvus Roost", "type": "standard_characters", "status": "registered",
        "reg_no": "7958029", "serial_no": "98967027",
        "registered_on": date(2025, 9, 23), "filed_on": date(2025, 1, 15), "first_use_on": date(2024, 10, 21),
        "classes": ["041"], "goods_services_registered": COACHING_41, "design_description": None,
        "watch_scope_text": "Sprout scope: CORVUS ROOST in 041 (courses, masterclasses, leadership, career management).",
        "classes_primary": ["041"], "classes_related": ["042", "009", "035", "045", "038"],
        "terms": ["CORVUS ROOST", "RAVEN ROOST", "RAVENS ROOST", "CROW ROOST", "CORVID ROOST"],
        "web_term": "Corvus Roost",
    },
    {
        "key": "muninn", "display_name": "Muninn (unregistered product name)", "type": "unregistered", "status": "unregistered",
        "reg_no": None, "serial_no": None, "registered_on": None, "filed_on": None, "first_use_on": None,
        "classes": [], "goods_services_registered": None, "design_description": None,
        "watch_scope_text": "Unregistered. Product name for Muninn, an AI chief of staff SaaS for independents. Any MUNINN/HUGINN filing in 009/035/042 could block a future filing.",
        "classes_primary": list(BUSINESS_PRIMARY), "classes_related": ["041", "038", "045"],
        "terms": ["MUNINN", "MUNIN", "MUNNIN", "HUGINN", "HUGIN", "HUGINN AND MUNINN"],
        "web_term": "Muninn",
    },
]

# Possible replacement names for Muninn (Dec 2026), watched so we learn early if one is taken. Not in use, so a
# hit is never an attorney escalation: triage caps candidate-only hits at watch, and the weekly email lists them
# in their own section. (name, terms, meaning, note)
RENAME_CANDIDATES = [
    ("Profectus", ["PROFECTUS"], "Latin: progress or advancement", "lead choice"),
    ("Incrementum", ["INCREMENTUM"], "Latin: growth or increase", None),
    ("Auctus", ["AUCTUS"], "Latin: growth or enlargement", None),
    ("Vǫxtr", ["VOXTR"], "Old Norse: growth", None),
    ("Gróa", ["GROA"], "Old Norse: to grow, also to heal", None),
    ("Ingwaz", ["INGWAZ"], "Elder Futhark rune linked to Ing (Freyr): a seed or stored potential", "runner-up"),
    ("Berkano", ["BERKANO"], "Elder Futhark rune: birch, new beginnings", None),
]


def _candidate_key(name: str) -> str:
    import unicodedata
    return "alt_" + "".join(c for c in unicodedata.normalize("NFKD", name.lower()) if c.isascii() and c.isalnum())


for _name, _terms, _meaning, _note in RENAME_CANDIDATES:
    MARKS.append({
        "key": _candidate_key(_name), "display_name": f"{_name} (Muninn rename candidate" + (f", {_note})" if _note else ")"),
        "type": "unregistered", "status": "candidate",
        "reg_no": None, "serial_no": None, "registered_on": None, "filed_on": None, "first_use_on": None,
        "classes": [], "goods_services_registered": None, "design_description": None,
        "watch_scope_text": f"Not in use. {_meaning}. Possible new name for the Muninn AI chief of staff SaaS; a filing "
                            f"or use for software, AI or productivity tools (009/035/042) would make it harder to adopt.",
        "classes_primary": list(BUSINESS_PRIMARY), "classes_related": ["041", "038", "045"],
        "terms": _terms,
        # Two targeted queries each; the bare word alone returns dictionary and mythology pages.
        "web_queries": [f'"{_terms[0].title()}" AI', f'"{_terms[0].title()}" software'],
    })

CANDIDATE_KEYS = {m["key"] for m in MARKS if m["status"] == "candidate"}

# Business-nature class weights (spec 2c). Used in the triage prompt.
CLASS_NOTES = {
    "041": "Education, coaching, podcasts (registered class)",
    "042": "SaaS, AI software services, PaaS (Muninn core) - primary",
    "009": "Downloadable software, apps, downloadable courses/podcasts - primary",
    "035": "Business management consulting, executive/admin support ('chief of staff') - primary",
    "045": "Personal growth and motivation consulting - related",
    "038": "Online forums, chat, communication platforms - related",
    "044": "Wellness and health consulting - related (downgraded)",
}

# Extra web queries (spec 5, section 2d note).
EXTRA_WEB_QUERIES = [
    '"Muninn" AI', '"Muninn" chief of staff', '"Muninn" software',
    '"Corvus" AI software', '"Corvus" chief of staff',
]

# Known baseline (not new, do not alert) and noise (never triaged). Spec 2, "Known baseline".
SEED_ENTITIES = [
    {"name": "Corvus Coaching", "kind": "known", "match_terms": ["CORVUS COACHING"], "domains": ["nowthenmagazine.com"], "note": "Life coach; 11/2026 Sprout knockout report"},
    {"name": "Corvus Innovation", "kind": "known", "match_terms": ["CORVUS INNOVATION"], "domains": ["corvusinnovation.com"], "note": "Executive career coaching; 11/2026 Sprout report"},
    {"name": "Corvus Consulting, LLC", "kind": "known", "match_terms": ["CORVUS CONSULTING"], "domains": ["corvus-consulting-llc.com"], "note": "Defense consulting; 11/2026 Sprout report"},
    {"name": "Corvus Wellness", "kind": "known", "match_terms": ["CORVUS WELLNESS"], "domains": ["corvuswellness.ca"], "note": "Massage therapy; 11/2026 Sprout report"},

    {"name": "Marvel Corvus Glaive / Corvus and Proxima", "kind": "noise", "match_terms": ["CORVUS GLAIVE", "CORVUS AND PROXIMA"], "domains": ["marvel.com"], "note": None},
    {"name": "Warhammer Corvus Corax", "kind": "noise", "match_terms": ["CORVUS CORAX"], "domains": ["warhammer.com", "games-workshop.com"], "note": None},
    {"name": "Epic Seven Dark Corvus", "kind": "noise", "match_terms": ["DARK CORVUS"], "domains": [], "note": None},
    {"name": "Corvus Insurance", "kind": "noise", "match_terms": ["CORVUS INSURANCE"], "domains": ["corvusinsurance.com"], "note": None},
    {"name": "Corvus Coffee", "kind": "noise", "match_terms": ["CORVUS COFFEE"], "domains": ["corvuscoffee.com"], "note": None},
    {"name": "Corvus Pharmaceuticals", "kind": "noise", "match_terms": ["CORVUS PHARMACEUTICALS", "CORVUS PHARMA"], "domains": ["corvuspharma.com"], "note": None},
    {"name": "Corvus Robotics", "kind": "noise", "match_terms": ["CORVUS ROBOTICS"], "domains": ["corvus-robotics.com"], "note": None},
    {"name": "Corvus Energy", "kind": "noise", "match_terms": ["CORVUS ENERGY"], "domains": ["corvusenergy.com"], "note": None},
    {"name": "Corvus Cycles", "kind": "noise", "match_terms": ["CORVUS CYCLES"], "domains": [], "note": None},
    {"name": "blackcrows Corvus ski", "kind": "noise", "match_terms": ["BLACKCROWS CORVUS", "BLACK CROWS CORVUS"], "domains": ["black-crows.com"], "note": None},
    {"name": "Corvus Airlines", "kind": "noise", "match_terms": ["CORVUS AIRLINES"], "domains": [], "note": None},
    {"name": "Wikipedia genus page", "kind": "noise", "match_terms": [], "domains": ["wikipedia.org"], "note": "Corvus genus page"},

    # Our own properties: skipped entirely.
    {"name": "Corvus Solutions (own site)", "kind": "own", "match_terms": [], "domains": ["corvussolutions.co"], "note": None},
    {"name": "@corvusbizops (own social)", "kind": "own", "match_terms": [], "domains": [], "note": "Matched by OWN_URLS (host + path)"},
    # The Corvus Effect podcast: matched only by (host, path) in OWN_URLS below, never by show title (a third
    # party's "Corvus Effect" podcast is what we want to catch) and never by free text such as the host's name,
    # which anyone could add to their own page. Entry kept so the seeded row's old match terms are cleared.
    {"name": "The Corvus Effect podcast (own)", "kind": "own", "match_terms": [], "domains": [],
     "note": "Matched by OWN_URLS (host + path) in seed.py"},
    {"name": "The Corvus Roost (own site)", "kind": "own", "match_terms": [], "domains": ["thecorvusroost.com"], "note": None},
]


# Own web properties identified by exact host and path (query, fragment and userinfo are never consulted).
# (host regex, path regex), both full matches; IDs come from the Nov 2026 runs.
OWN_URLS = [
    (r"podcasts\.apple\.com", r"/[a-z]{2}/podcast/[^/]+/id1780342717/?"),
    (r"open\.spotify\.com", r"/show/1B5ETAVPztjMXPhRwUj8P0/?"),
    (r"music\.amazon\.(com|co\.uk|co\.jp|de|fr|it|es|ca|com\.au|in|com\.br|com\.mx)",
     r"(/[a-z]{2}-[a-z]{2})?/podcasts/b10758a5-a0d8-4500-b132-ac8191807e71(/.*)?"),
    (r"(www\.)?buzzsprout\.com", r"/2420590(/.*)?"),
    (r"(www\.)?podash\.com", r"/podcast/7095457/?"),
    (r"(www\.)?chatpods\.com", r"/search/show/84u86JMBkt4OByIsy0vu/?"),
    (r"(www\.)?linkedin\.com", r"/in/scott-raven-711a7519a/?"),
    # @corvusbizops social profiles (the profile and anything under it, e.g. a post)
    (r"(www\.|mobile\.)?(x|twitter)\.com", r"/corvusbizops(/.*)?"),
    (r"(www\.)?(instagram|threads|tiktok)\.(com|net)", r"/@?corvusbizops(/.*)?"),
    (r"(www\.|m\.)?(facebook|youtube)\.com", r"/@?corvusbizops(/.*)?"),
    (r"(www\.)?linkedin\.com", r"/company/corvusbizops(/.*)?"),
]
