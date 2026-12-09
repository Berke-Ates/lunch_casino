from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import menus
from settings import DEFAULTS


class MenuConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = deepcopy(DEFAULTS)
        self.config.update(translations_dir=self.temp.name,
                           translation_cache=str(Path(self.temp.name) / 'cache.json'))
        menus._cache.clear()
        menus._down.clear()

    def tearDown(self):
        self.temp.cleanup()

    def test_default_and_link_only_sources_never_fetch(self):
        with patch.object(menus, '_get', side_effect=AssertionError('unexpected network')):
            self.assertEqual(menus.get_menus(settings=self.config), {})
            self.config['menu_sources'] = [{'name': 'Cafe', 'url': 'https://example.com/menu'}]
            self.assertEqual(menus.get_menus(settings=self.config)['Cafe']['url'], 'https://example.com/menu')

    def test_inline_dictionary_translation_and_source_fallback(self):
        self.config['menu_sources'] = [{'name': 'Cafe', 'kind': 'inline', 'language': 'en',
            'sections': [{'title': 'Lunch', 'items': [{'name': 'Soup'}, {'name': 'Unknown dish'}]}]}]
        dictionary = Path(self.temp.name) / 'menu.fr.json'
        dictionary.write_text(json.dumps({'Lunch': 'Déjeuner', 'Soup': 'Soupe'}))
        with patch.object(menus.urllib.request, 'urlopen', side_effect=AssertionError('unexpected network')):
            result = menus.get_menus(lang='fr', settings=self.config)['Cafe']['sections'][0]
        self.assertEqual(result['title'], 'Déjeuner')
        self.assertEqual(result['items'], [{'name': 'Soupe'}, {'name': 'Unknown dish'}])
        dictionary.write_text(json.dumps({'Soup': 'Potage'}))
        result = menus.get_menus(lang='fr', settings=self.config)['Cafe']['sections'][0]
        self.assertEqual(result['items'][0]['name'], 'Potage')
        self.assertEqual(self.config['menu_sources'][0]['sections'][0]['items'][0]['name'], 'Soup')
        self.assertFalse(Path(self.config['translation_cache']).exists())

    def test_online_requires_opt_in_and_cache_is_language_specific(self):
        calls = []
        def provider(strings, source, target):
            calls.append((source, target))
            return [f'{target} value' for _ in strings]
        with patch.object(menus, 'PROVIDERS', [('mock', provider)]):
            self.assertEqual(menus._translate(['Unlisted word'], 'en', 'fr', self.config), (['Unlisted word'], False))
            self.assertEqual(calls, [])
            self.config['menu_translation_online'] = True
            self.assertEqual(menus._translate(['Unlisted word'], 'en', 'fr', self.config), (['fr value'], True))
            self.assertEqual(menus._translate(['Unlisted word'], 'en', 'es', self.config), (['es value'], True))
            self.config['menu_translation_online'] = False
            self.assertEqual(menus._translate(['Unlisted word'], 'en', 'fr', self.config), (['fr value'], True))
        self.assertEqual(calls, [('en', 'fr'), ('en', 'es')])

    def test_translation_dictionary_beats_glossary(self):
        (Path(self.temp.name) / 'menu.en.json').write_text(json.dumps({'Kartoffeln': 'Potatoes, team wording'}))
        self.assertEqual(menus._translate(['Kartoffeln'], 'de', 'en', self.config), (['Potatoes, team wording'], True))

    def test_legacy_cache_read_without_rewrite(self):
        path = Path(self.config['translation_cache'])
        text = json.dumps({'Mystery word': 'Cached text'})
        path.write_text(text)
        self.assertEqual(menus._translate(['Mystery word'], 'de', 'en', self.config), (['Cached text'], True))
        self.assertEqual(path.read_text(), text)

    def test_adapter_failure_isolated_and_weekend_optional(self):
        self.config['menu_sources'] = [
            {'name': 'Broken', 'kind': 'weekly_text', 'url': 'https://example.com'},
            {'name': 'Weekend', 'kind': 'weekly_text', 'url': 'https://example.com', 'weekdays_only': True},
            {'name': 'Always', 'kind': 'inline', 'sections': [{'title': 'Lunch', 'items': [{'name': 'Soup'}]}]}]
        with patch.object(menus, '_get', side_effect=RuntimeError('unavailable')):
            result = menus.get_menus(date(2026, 12, 5), settings=self.config)
        self.assertIn('Could not load', result['Broken']['note'])
        self.assertEqual(result['Weekend']['note'], 'Weekend')
        self.assertTrue(result['Always']['sections'])
