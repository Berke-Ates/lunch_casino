"""Theme selection. A theme is a folder under themes/ with theme.css and/or theme.js (styling only).

THEME env var: "auto" (default) picks by date from themes/schedule.json; a folder name forces
that theme; "" or "none" forces the plain default look. Outside every scheduled range, no theme.
"""
import json
import os
import re
from settings import SETTINGS, project_path
from datetime import date, timedelta

THEMES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "themes")
SCHEDULE_FILE = str(project_path(SETTINGS["theme_schedule"]))
_NAME = re.compile(r"^[a-z0-9_-]+$")


def exists(name):
    return bool(name) and bool(_NAME.match(name)) and os.path.isdir(os.path.join(THEMES_DIR, name))


def easter(year):
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    j, k = c // 4, c % 4
    m = (a + 11 * h) // 319
    r = (2 * e + 2 * j - k - h + m + 32) % 7
    n = (h - m + r + 90) // 25
    return date(year, n, (h - m + r + n + 19) % 32)


# --- Hebrew calendar (Dershowitz-Reingold; fixed day == date.toordinal()) ---
_HEB_EPOCH = -1373427


def _heb_leap(y):
    return (7 * y + 1) % 19 < 7


def _heb_elapsed(y):
    months = (235 * y - 234) // 19
    days = 29 * months + (12084 + 13753 * months) // 25920
    return days + 1 if (3 * (days + 1)) % 7 < 3 else days


def _heb_newyear(y):
    n0, n1, n2 = _heb_elapsed(y - 1), _heb_elapsed(y), _heb_elapsed(y + 1)
    delay = 2 if n2 - n1 == 356 else (1 if n1 - n0 == 382 else 0)
    return _HEB_EPOCH + n1 + delay


def _heb_month_len(y, m):
    days = _heb_newyear(y + 1) - _heb_newyear(y)
    if m in (2, 4, 6, 10, 13) or (m == 12 and not _heb_leap(y)):
        return 29
    if (m == 8 and days % 10 != 5) or (m == 9 and days % 10 == 3):
        return 29
    return 30


def _heb_fixed(y, m, d):
    """Month numbering: 1=Nisan .. 7=Tishri .. 12=Adar (13=Adar II in leap years)."""
    total = _heb_newyear(y) + d - 1
    if m < 7:
        total += sum(_heb_month_len(y, k) for k in range(7, (13 if _heb_leap(y) else 12) + 1))
        total += sum(_heb_month_len(y, k) for k in range(1, m))
    else:
        total += sum(_heb_month_len(y, k) for k in range(7, m))
    return total


def _heb_in_gregorian_year(year, month_of, day):
    """Date of a Hebrew-calendar day (month_of(hebrew_year) -> month) falling in Gregorian `year`."""
    for hy in (year + 3760, year + 3761):
        d = date.fromordinal(_heb_fixed(hy, month_of(hy), day))
        if d.year == year:
            return d


# name -> (month_of(hebrew_year), day). First day of the holiday; use +N/-N for other days.
_HEBREW = {
    "roshhashanah": (lambda hy: 7, 1),
    "sukkot": (lambda hy: 7, 15),
    "hanukkah": (lambda hy: 9, 25),
    "purim": (lambda hy: 13 if _heb_leap(hy) else 12, 14),
    "pesach": (lambda hy: 1, 15),
    "shavuot": (lambda hy: 3, 6),
}


def _resolve(spec, year):
    """'MM-DD', 'easter[+-N]' or a Hebrew holiday ('hanukkah[+-N]', ...) -> date in `year`."""
    m = re.match(r"^([a-z]+)([+-]\d+)?$", spec)
    if m:
        offset = timedelta(days=int(m.group(2) or 0))
        if m.group(1) == "easter":
            return easter(year) + offset
        month_of, day = _HEBREW[m.group(1)]
        return _heb_in_gregorian_year(year, month_of, day) + offset
    month, day = spec.split("-")
    return date(year, int(month), int(day))


def _in_range(today, start, end):
    s, e = _resolve(start, today.year), _resolve(end, today.year)
    if s <= e:
        return s <= today <= e
    return today >= s or today <= e  # wraps the new year, e.g. 12-27 .. 01-03


def scheduled(today=None):
    today = today or date.today()
    try:
        with open(SCHEDULE_FILE) as f:
            schedule = json.load(f)
        for name, ranges in schedule.items():  # first match wins
            if exists(name) and any(_in_range(today, a, b) for a, b in ranges):
                return name
    except Exception:
        pass  # a broken schedule must never break the app
    return ""


def info(name):
    """Display title/emoji from themes/<name>/theme.json; falls back to the folder name."""
    meta = {}
    try:
        with open(os.path.join(THEMES_DIR, name, "theme.json")) as f:
            meta = json.load(f)
    except Exception:
        pass
    return {"name": name, "title": str(meta.get("title") or name), "emoji": str(meta.get("emoji") or "🎨")}


def listing():
    return sorted((info(n) for n in os.listdir(THEMES_DIR) if exists(n)), key=lambda t: t["title"])


def active(override=None):
    """Theme name to use now ('' = none). `override` is a ?theme= preview or the user's saved
    choice: a theme folder, "none" for the plain look, anything else (e.g. "auto") = by date."""
    if override == "none":
        return ""
    if override is not None and exists(override):
        return override
    mode = os.environ.get("THEME", "auto")
    if mode == "auto":
        return scheduled()
    return mode if exists(mode) else ""
