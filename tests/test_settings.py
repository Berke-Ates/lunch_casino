from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from settings import DEFAULTS, load_settings, validate


class SettingsTests(unittest.TestCase):
    def test_example_is_generic_and_offline(self):
        config = load_settings('config.example.json')
        self.assertNotIn('users', config)
        self.assertNotIn('users', DEFAULTS)
        self.assertEqual(config['menu_sources'], [])
        self.assertFalse(config['menu_translation_online'])

    def test_explicit_config_accepts_legacy_users_food_and_locale(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps({'users': ['Taylor', 'Morgan'], 'options': ['Soup'],
                                        'languages': ['en', 'fr'], 'default_language': 'fr'}))
            with patch.dict(os.environ, {'CAVEVOTE_CONFIG': str(path)}):
                config = load_settings()
            self.assertEqual(config['users'], ['Taylor', 'Morgan'])
            self.assertEqual(config['options'], ['Soup'])
            self.assertEqual(config['default_language'], 'fr')

    def test_invalid_settings_report_errors(self):
        cases = [dict(users=[]), dict(users=['Alex', 'Alex']), dict(options=['__pass__']),
                 dict(options=[DEFAULTS['special_outcome']]), dict(special_weight=float('nan')),
                 dict(special_weight=True), dict(special_weight=0), dict(languages=['../en']),
                 dict(default_language='fr'), dict(menu_translation_online='yes'), dict(typo=True),
                 dict(menu_sources=[{'name': 'Cafe', 'url': 'javascript:alert(1)'}]),
                 dict(menu_sources=[{'name': 'Cafe', 'url': 'https://user:pass@example.com'}]),
                 dict(menu_sources=[{'name': 'Cafe', 'kind': 'inline', 'sections': 'wrong'}])]
        for overrides in cases:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                validate({**deepcopy(DEFAULTS), **overrides})

    def test_missing_explicit_path_fails_instead_of_using_team_defaults(self):
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
            load_settings(Path(directory) / 'missing.json')
