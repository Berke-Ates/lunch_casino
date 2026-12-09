"""Server-side scrapers for today's lunch menus. Stdlib only (+ pdftotext CLI)."""
import html
from copy import deepcopy
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import glossary
from settings import LANGUAGE, SETTINGS, project_path

UA = "Mozilla/5.0 (cavevote menu fetcher)"
TTL = 12 * 60 * 60
DAYS_DE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS_DE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
             "September", "Oktober", "November", "Dezember"]

def _get(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read()
    return data if binary else data.decode("utf-8", errors="replace")


def _strip(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _text_lines(h):
    h = re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", "", h)
    h = re.sub(r"(?i)</(p|div|li|h\d|tr|br|span)>|<br\s*/?>", "\n", h)
    h = html.unescape(re.sub(r"<[^>]+>", " ", h))
    return [re.sub(r"\s+", " ", l).strip() for l in h.split("\n") if l.strip()]


def weekly_text(source, today):
    lines = _text_lines(_get(source.get("fetch_url", source["url"])))
    start = next(i for i, l in enumerate(lines) if l.startswith(source.get("heading", "Weekly Menu")))
    day = DAYS_DE[today.weekday()]
    out, grab = [], False
    for l in lines[start + 1:]:
        if l in DAYS_DE:
            grab = l == day
            continue
        if grab:
            out.append(l)
    if not out:
        return []
    return [{"title": day, "items": [{"name": out[0], "desc": " · ".join(out[1:])}]}]


def dated_text(source, today):
    lines = _text_lines(_get(source.get("fetch_url", source["url"])))
    stamp = today.strftime("%d.%m.%Y")
    sections = []
    for i, l in enumerate(lines):
        if l.endswith(stamp) and i + 2 < len(lines):
            sections.append({"title": "Daily Lunch", "items": [{"name": lines[i + 1], "price": lines[i + 2]}]})
    if "Weekly Specials" in lines:
        i = lines.index("Weekly Specials")
        items = []
        j = i + 1
        while j + 2 < len(lines) and lines[j] != "Klassiker":
            items.append({"name": f"{lines[j]}: {lines[j + 1]}", "price": lines[j + 2]})
            j += 3
        if items:
            sections.append({"title": "Weekly Specials", "items": items})
    return sections


def food2050(source, today):
    iso = today.isocalendar()
    url = source.get("fetch_url", source["url"])
    separator = "&" if "?" in url else "?"
    h = _get(f"{url}{separator}week={iso[1]}&year={iso[0]}&day={iso[2]}")
    # small-screen section = single day; skip the all-week table before it
    # (the class name also appears in an earlier <style> block, so anchor on the dated day header)
    heads = [m.start() for m in re.finditer(r"shared__Day[^>]*>[^<]*(?:<!--[^>]*-->[^<]*)*\d\d\.\d\d\.\d{4}", h)]
    if not heads:
        return []
    h = h[heads[-1]:]
    sections = []
    pat = re.compile(
        r'ItemDisplayName[^>]*>(.*?)</p>|DishName__Name[^>]*>(.*?)</span>|DishName__Description[^>]*>(.*?)</span>')
    for m in pat.finditer(h):
        if m.group(1) is not None:
            sections.append({"title": _strip(m.group(1)), "items": []})
        elif sections and m.group(2) is not None:
            sections[-1]["items"].append({"name": _strip(m.group(2)), "desc": ""})
        elif sections and sections[-1]["items"]:
            sections[-1]["items"][-1]["desc"] = _strip(m.group(3))
    return [s for s in sections if s["items"]]


def heading_list(source, today):
    h = html.unescape(_get(source.get("fetch_url", source["url"])))
    day = DAYS_DE[today.weekday()]
    m = re.search(r'"header":\[0,"%s"\],"bodytext":\[0,"(.*?)"\]' % day, h)
    if not m:
        return []
    names = [_strip(x) for x in re.findall(r"(?s)<h4(?:\s[^>]*)?>(.*?)</h4>", m.group(1).replace("\\r\\n", " "))]
    return [{"title": day, "items": [{"name": n} for n in names if n]}] if names else []


def pdf_columns(source, today):
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("Install pdftotext to use the pdf_columns menu adapter")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(_get(source.get("fetch_url", source["url"]), binary=True))
        f.flush()
        txt = subprocess.run([exe, "-layout", f.name, "-"], capture_output=True, text=True, timeout=30, check=True).stdout
    lines = txt.splitlines()
    day = DAYS_DE[today.weekday()]
    stamp = f"{today.day:02d}. {MONTHS_DE[today.month - 1]}"
    start = next((i for i, l in enumerate(lines) if l.startswith(day)), None)
    if start is None or start + 1 >= len(lines) or stamp not in lines[start + 1]:
        return []  # PDF is for another week
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].split(" ")[0] in DAYS_DE or not lines[i].strip()), len(lines))
    block = lines[start:end]
    # column offsets from the day's first row: [day label, col1, col2, ...]
    offs = [m.start() for m in re.finditer(r"\S+(?: \S+)*", lines[start])][1:]
    header = next(l for l in lines if "Mittags-Hit" in l)
    titles = [m.group() for m in re.finditer(r"\S+(?: \S+)*", header)]
    sections = []
    for ci, off in enumerate(offs):
        hi = offs[ci + 1] if ci + 1 < len(offs) else None
        parts = [l[off:hi].strip() for l in block]
        parts = [p for p in parts if p]
        if not parts or parts[0] == "Geschlossen":
            continue
        price = next((p for p in parts if re.fullmatch(r"\d+\.\d\d", p)), None)
        body = [p for p in parts if p != price]
        sections.append({"title": titles[ci] if ci < len(titles) else "", "items": [
            {"name": body[0], "desc": " ".join(body[1:]), "price": price}]})
    return sections


ADAPTERS = {
    'weekly_text': weekly_text,
    'dated_text': dated_text,
    'food2050': food2050,
    'heading_list': heading_list,
    'pdf_columns': pdf_columns,
}
RETRY_TTL = 120
COOLDOWN = 300
_tlock = threading.Lock()
_cache = {}
_down = {}
_SEP = re.compile(r'(\s*[,|·:;]\s*)')
_WORDS = re.compile(r'[^\W\d_]')


def _dictionary(config, target):
    path = project_path(config['translations_dir']) / f'menu.{target}.json'
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in data.items()):
        raise ValueError(f'{path} must contain a JSON object mapping text to translations')
    return data


def _load_tcache(config):
    try:
        data = json.loads(project_path(config['translation_cache']).read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            return {}
        if all(isinstance(v, str) for v in data.values()):
            return {'de:en': data}  # Previous versions stored only German-to-English entries.
        return {key: value for key, value in data.items() if isinstance(value, dict)
                and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())}
    except (OSError, ValueError):
        return {}


def _save_tcache(config, cache):
    path = project_path(config['translation_cache'])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            json.dump(cache, stream, ensure_ascii=False)
            temporary = stream.name
        os.replace(temporary, path)
    except OSError:
        pass  # A read-only cache must not make menus unavailable.


def _gtx(strings, source, target):
    query = urllib.parse.urlencode({'client': 'gtx', 'sl': source, 'tl': target, 'dt': 't'})
    body = urllib.parse.urlencode({'q': '\n'.join(s.replace('\n', ' ') for s in strings)}).encode()
    req = urllib.request.Request('https://translate.googleapis.com/translate_a/single?' + query,
                                 data=body, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=20) as response:
        return ''.join(part[0] for part in json.loads(response.read())[0] if part[0]).split('\n')


def _dict_chrome(strings, source, target):
    query = urllib.parse.urlencode({'client': 'dict-chrome-ex', 'sl': source, 'tl': target})
    body = urllib.parse.urlencode([('q', s.replace('\n', ' ')) for s in strings]).encode()
    req = urllib.request.Request('https://clients5.google.com/translate_a/t?' + query,
                                 data=body, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=20) as response:
        result = json.loads(response.read())
    return [value[0] if isinstance(value, list) else value for value in result]


PROVIDERS = [('gtx', _gtx), ('dict-chrome', _dict_chrome)]


def _segments(text):
    parts = _SEP.split(text.replace('\n', ' '))
    return [(parts[i], parts[i - 1] if i else '') for i in range(0, len(parts), 2)]


def _translate(strings, source='de', target='en', settings=None):
    config = settings or SETTINGS
    if not LANGUAGE.fullmatch(source) or not LANGUAGE.fullmatch(target):
        raise ValueError('Invalid menu language code')
    if source == target:
        return list(strings), True
    overrides = _dictionary(config, target)
    with _tlock:
        cache = _load_tcache(config)
        translations = cache.setdefault(f'{source}:{target}', {})
        local, todo = {}, []
        for text in dict.fromkeys(strings):
            if text in overrides:
                continue
            for segment, _ in _segments(text):
                key = segment.strip()
                if not key or key in local or key in todo:
                    continue
                if key in overrides:
                    local[key] = overrides[key]
                    continue
                hit = glossary.translate_segment(key, first=True) if (source, target) == ('de', 'en') else None
                if hit is not None:
                    local[key] = hit
                elif key in translations:
                    continue
                elif _WORDS.search(key):
                    todo.append(key)
                else:
                    local[key] = key
        updated = False
        if config['menu_translation_online']:
            for offset in range(0, len(todo), 40):
                chunk = todo[offset:offset + 40]
                for name, provider in PROVIDERS:
                    if _down.get((name, source, target), 0) > time.time():
                        continue
                    try:
                        output = [item.strip() for item in provider(chunk, source, target)]
                        if len(output) != len(chunk):
                            raise ValueError('line count mismatch')
                        if (source, target) == ('de', 'en'):
                            output = [glossary.fix_leftovers(item) for item in output]
                        translations.update(zip(chunk, output))
                        updated = True
                        break
                    except Exception:
                        _down[(name, source, target)] = time.time() + COOLDOWN
        if updated:
            _save_tcache(config, cache)
        results, complete = [], True
        for text in strings:
            if text in overrides:
                results.append(overrides[text])
                continue
            parts = []
            for segment, separator in _segments(text):
                key = segment.strip()
                translated = local.get(key, translations.get(key))
                if translated is None:
                    complete = complete and not key
                    translated = segment
                else:
                    translated = segment[:len(segment) - len(segment.lstrip())] + translated + segment[len(segment.rstrip()):]
                    if separator.strip() == ',' and translated[:1].isupper() and not translated[1:2].isupper():
                        translated = translated[:1].lower() + translated[1:]
                parts.append(separator + translated)
            results.append(''.join(parts))
        return results, complete


def _translate_sections(sections, source, target, config):
    refs = [(item, key) for section in sections for item in [section] + section['items']
            for key in ('title', 'name', 'desc') if item.get(key)]
    values, complete = _translate([item[key] for item, key in refs], source, target, config)
    for (item, key), value in zip(refs, values):
        item[key] = value
    return complete


def _fetch_one(source, today, lang, config):
    # Cache raw menus only: editing a translation dictionary takes effect immediately.
    key = json.dumps(source, sort_keys=True)
    hit = _cache.get(key)
    kind = source.get('kind', 'link')
    if kind == 'link':
        return {'sections': [], 'note': 'Open the menu link', 'url': source['url']}
    try:
        if source.get('weekdays_only', False) and today.weekday() >= 5:
            sections, note = [], 'Weekend'
        elif kind == 'inline':
            sections, note = deepcopy(source.get('sections', [])), None
        elif hit and hit[0] == today and time.time() - hit[1] < TTL:
            sections, note = deepcopy(hit[2]), None
        else:
            sections = ADAPTERS[kind](source, today)
            _cache[key] = (today, time.time(), deepcopy(sections))
            note = None
        _translate_sections(sections, source.get('language', 'en'), lang, config)
        return {'sections': sections, 'note': note or (None if sections else 'No menu found for today'),
                'url': source.get('url', '')}
    except Exception:
        if hit:
            return {'sections': deepcopy(hit[2]), 'note': 'Showing the last available menu', 'url': source.get('url', '')}
        return {'sections': [], 'note': 'Could not load menu', 'url': source.get('url', '')}


def get_menus(today=None, lang='en', settings=None):
    config = settings or SETTINGS
    today = today or date.today()
    sources = config['menu_sources']
    if not sources:
        return {}
    with ThreadPoolExecutor(max_workers=min(len(sources), 16)) as pool:
        results = list(pool.map(lambda source: _fetch_one(source, today, lang, config), sources))
    return {source['name']: result for source, result in zip(sources, results)}
