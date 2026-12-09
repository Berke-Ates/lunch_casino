"""JSON UI catalogs with English fallback and optional private overrides."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
LOCALES = ROOT / 'locales'
_CODE = re.compile(r'^[A-Za-z][A-Za-z0-9_-]*$')


def _read(path):
    if not path.is_file():
        return {}
    with path.open(encoding='utf-8') as source:
        values = json.load(source)
    if not isinstance(values, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in values.items()):
        raise ValueError(f'{path}: translations must map strings to strings')
    return values


def catalog(language, overrides=None):
    if not isinstance(language, str) or not _CODE.fullmatch(language):
        language = 'en'
    result = _read(LOCALES / 'en.json')
    if language != 'en':
        result['_name'] = language
        result.update(_read(LOCALES / f'{language}.json'))
    if overrides:
        directory = Path(overrides)
        if not directory.is_absolute():
            directory = ROOT / directory
        result.update(_read(directory / f'ui.{language}.json'))
    return result


def translate(messages, key, **values):
    text = messages.get(key, key)
    if values:
        try:
            return text.format(**values)
        except (KeyError, ValueError, IndexError, AttributeError):
            return key.format(**values)
    return text


def format_date(value, messages):
    weekdays = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
    months = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')
    return translate(messages, '{weekday}, {day} {month} {year}',
                     weekday=translate(messages, weekdays[value.weekday()]), day=f'{value.day:02}',
                     month=translate(messages, months[value.month - 1]), year=value.year)
