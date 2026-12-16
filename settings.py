"""Editable team settings. Relative paths are resolved from the project directory."""
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DEFAULTS = {
    'options': ['Pizza', 'Salad', 'Sandwiches'],
    'title': 'Lunch Vote',
    'host': '127.0.0.1',
    'port': 5000,
    'default_language': 'en',
    'languages': ['en'],
    'menu_sources': [],
    'menu_translation_online': False,
    'theme_schedule': 'themes/schedule.json',
    'translations_dir': 'local/translations',
    'translation_cache': 'data/translations.json',
    'special_outcome': 'Figure it out 🗣️',
    'special_weight': 0.1,
}
KINDS = {'link', 'inline', 'weekly_text', 'dated_text', 'food2050', 'heading_list', 'pdf_columns'}
LANGUAGE = re.compile(r'^[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*$')


def project_path(value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


def _strings(value, name, nonempty=True):
    if not isinstance(value, list) or (nonempty and not value):
        raise ValueError(f'{name} must be a nonempty list of strings')
    if any(not isinstance(item, str) or not item.strip() or item != item.strip() for item in value):
        raise ValueError(f'{name} entries must be nonempty strings without surrounding whitespace')
    if len(value) != len(set(value)):
        raise ValueError(f'{name} entries must be unique')


def _url(value, name):
    if not isinstance(value, str):
        raise ValueError(f'{name} must be an http(s) URL')
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f'{name} must be an http(s) URL without credentials')


def validate(config):
    unknown = set(config) - set(DEFAULTS) - {'users'}
    if unknown:
        raise ValueError(f'Unknown configuration keys: {", ".join(sorted(unknown))}')
    if 'users' in config:
        _strings(config['users'], 'users')
    for key in ('options', 'languages'):
        _strings(config[key], key)
    for key in ('title', 'host', 'special_outcome', 'theme_schedule', 'translations_dir', 'translation_cache'):
        if not isinstance(config[key], str) or not config[key].strip():
            raise ValueError(f'{key} must be a nonempty string')
    if any(not LANGUAGE.fullmatch(code) for code in config['languages']):
        raise ValueError('languages must contain language codes such as en, de, or pt-BR')
    if config['default_language'] not in config['languages']:
        raise ValueError('default_language must be listed in languages')
    if '__pass__' in config['options'] or config['special_outcome'] in config['options'] or config['special_outcome'] == '__pass__':
        raise ValueError('options and special_outcome must not use reserved vote values')
    if isinstance(config['port'], bool) or not isinstance(config['port'], int) or not 1 <= config['port'] <= 65535:
        raise ValueError('port must be an integer between 1 and 65535')
    weight = config['special_weight']
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight <= 0:
        raise ValueError('special_weight must be a positive finite number')
    if not isinstance(config['menu_translation_online'], bool):
        raise ValueError('menu_translation_online must be true or false')
    if not isinstance(config['menu_sources'], list):
        raise ValueError('menu_sources must be a list')
    names = []
    for source in config['menu_sources']:
        if not isinstance(source, dict):
            raise ValueError('Each menu source must be an object')
        name = source.get('name')
        _strings([name], 'menu source name')
        names.append(name)
        kind = source.get('kind', 'link')
        if kind not in KINDS:
            raise ValueError(f'Unknown menu source kind: {kind}')
        if 'url' in source:
            _url(source['url'], f'{name}.url')
        elif kind != 'inline':
            raise ValueError(f'{name}.url is required')
        if 'fetch_url' in source:
            _url(source['fetch_url'], f'{name}.fetch_url')
        if not isinstance(source.get('language', 'en'), str) or not LANGUAGE.fullmatch(source.get('language', 'en')):
            raise ValueError(f'{name}.language must be a language code')
        if not isinstance(source.get('weekdays_only', False), bool):
            raise ValueError(f'{name}.weekdays_only must be true or false')
        if kind == 'inline':
            sections = source.get('sections', [])
            if not isinstance(sections, list):
                raise ValueError(f'{name}.sections must be a list')
            for section in sections:
                if not isinstance(section, dict) or not isinstance(section.get('title', ''), str) or not isinstance(section.get('items'), list):
                    raise ValueError(f'{name}.sections require a title and items list')
                for item in section['items']:
                    if not isinstance(item, dict) or not isinstance(item.get('name'), str) or any(not isinstance(v, str) for v in item.values()):
                        raise ValueError(f'{name}.items must contain string name/desc/price fields')
    _strings(names, 'menu source names', nonempty=False)
    return config


def load_settings(path=None):
    explicit = path is not None or 'CAVEVOTE_CONFIG' in os.environ
    path = path if path is not None else os.environ.get('CAVEVOTE_CONFIG', 'local/config.json')
    config = deepcopy(DEFAULTS)
    filename = project_path(path)
    if explicit or filename.exists():
        try:
            overrides = json.loads(filename.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError(f'Cannot read configuration {filename}: {exc}') from exc
        if not isinstance(overrides, dict):
            raise ValueError('Configuration must be a JSON object')
        config.update(overrides)
    return validate(config)


SETTINGS = load_settings()
