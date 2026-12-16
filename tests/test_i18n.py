import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import app as lunch
import i18n
from settings import DEFAULTS


class LocalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.settings = {**DEFAULTS, 'languages': ['en', 'de', 'fr'],
                         'translations_dir': str(self.directory)}
        self.patch = patch.object(lunch, 'SETTINGS', self.settings)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.options = patch.object(lunch, 'OPTIONS', ['Pizza', 'Salad'])
        self.options.start()
        self.addCleanup(self.options.stop)
        lunch.app.config.update(TESTING=True, CAVEVOTE_DATABASE=str(self.directory / 'test.sqlite3'))
        self.addCleanup(lunch.app.config.pop, 'CAVEVOTE_DATABASE', None)
        self.client = lunch.app.test_client()

    def override(self, language, values):
        (self.directory / f'ui.{language}.json').write_text(json.dumps(values), encoding='utf-8')

    def test_third_language_and_english_fallback_persist_across_routes(self):
        self.override('fr', {'_name': 'Français', "Today's vote": 'Vote du jour', 'Pizza': 'Pizza du jour'})
        response = self.client.get('/?lang=fr')
        page = response.get_data(as_text=True)
        self.assertIn('<html lang="fr">', page)
        self.assertIn('Français', page)
        self.assertIn('Vote du jour', page)
        self.assertIn('language=fr;', response.headers['Set-Cookie'])
        page = self.client.post('/join', data={'name': 'Alex'}, follow_redirects=True).get_data(as_text=True)
        self.assertIn('Pizza du jour', page)
        self.assertIn('value="Pizza"', page)
        self.assertIn('Place Your Bets', page)
        self.assertIn('<html lang="fr">', self.client.get('/history').get_data(as_text=True))
        with patch.object(lunch.menus, 'get_menus', return_value={}) as menu:
            self.client.get('/menus.json')
            menu.assert_called_once_with(lang='fr')
        self.client.post('/vote', data={'options': 'Pizza'})
        self.assertEqual(self.client.post('/spin').get_json()['winner'], 'Pizza')
        self.assertIn('Pizza du jour', self.client.get('/history').get_data(as_text=True))
        self.client.get('/?lang=de')
        self.assertEqual(self.client.get('/state.json').get_json()['winner'], 'Pizza')
        self.assertEqual(lunch.get_store().records()[0]['winner'], 'Pizza')

    def test_german_catalog_and_unknown_language_fallback(self):
        self.assertIn('Heutige Abstimmung', self.client.get('/?lang=de').get_data(as_text=True))
        response = self.client.get('/?lang=invalid')
        self.assertIn('<html lang="en">', response.get_data(as_text=True))
        self.assertNotIn('Set-Cookie', response.headers)
        self.assertEqual(i18n.translate({'Hello {name}': 'Hallo {wrong}'}, 'Hello {name}', name='Alex'), 'Hello Alex')
        self.assertEqual(i18n.catalog('fr', self.directory)['_name'], 'fr')

    def test_language_picker_shows_configured_names_and_current_choice_on_both_pages(self):
        self.override('fr', {'_name': 'Français canadien', 'Language': 'Langue'})
        self.override('de', {'_name': 'Schweizer Hochdeutsch'})
        for route in ('/', '/history'):
            with self.subTest(route=route):
                page = self.client.get(route, query_string={'lang': 'fr', 'theme': 'winter', 'period': 'all'}).get_data(as_text=True)
                self.assertIn('aria-controls="language-menu" aria-expanded="false" aria-label="Langue: Français canadien"', page)
                self.assertIn('id="language-menu" role="group" aria-labelledby="language-picker" hidden', page)
                self.assertIn('data-language="fr" lang="fr" aria-current="true">Français canadien</button>', page)
                self.assertIn('data-language="de" lang="de">Schweizer Hochdeutsch</button>', page)
                self.assertIn('data-language="en" lang="en">English</button>', page)
                self.assertIn('/theme/winter/theme.css', page)
                if route == '/history':
                    self.assertRegex(page, r'<option value="all"\s+selected>')
                    self.assertNotIn('id="tp-btn"', page)

    def test_single_language_hides_language_picker_without_hiding_theme_picker(self):
        self.settings['languages'] = ['en']
        vote = self.client.get('/').get_data(as_text=True)
        self.assertIn('id="tp-btn"', vote)
        self.assertNotIn('id="language-picker"', vote)
        history = self.client.get('/history').get_data(as_text=True)
        self.assertNotIn('id="preference-pickers"', history)

    def test_theme_picker_keeps_existing_choices_and_scheduled_theme_label(self):
        with patch.object(lunch.themes, 'scheduled', return_value='winter'):
            page = self.client.get('/?lang=en&theme=auto').get_data(as_text=True)
        winter = lunch.themes.info('winter')
        label = f"{winter['emoji']} {winter['title']}"
        self.assertIn(f'>{label}</button>', page[page.index('id="tp-btn"'):page.index('id="tp-menu"')])
        self.assertIn(f'data-theme="auto" aria-current="true">📅 Auto — Today: {label}', page)
        self.assertIn('data-theme="none">🎰 Classic</button>', page)
        self.assertCountEqual(re.findall(r' data-theme="([^"]+)"', page),
                              ['auto', 'none', *(theme['name'] for theme in lunch.themes.listing())])

    def test_catalog_and_branding_escape_html_and_script_context(self):
        payload = '</script><script>alert("x")</script>'
        self.settings['title'] = payload
        self.override('fr', {"Today's vote": payload, '🎉 Winner': payload})
        page = self.client.get('/?lang=fr').get_data(as_text=True)
        self.assertNotIn(payload, page)
        self.assertIn('&lt;/script&gt;', page)
        self.assertIn(r'\u003c/script\u003e', page)
        self.client.post('/join', data={'name': 'Alex'})
        self.client.post('/vote', data={'custom_option': '<img src=x onerror=x>'})
        self.client.post('/spin')
        page = self.client.get('/history').get_data(as_text=True)
        self.assertNotIn('<img src=x onerror=x>', page)
        self.assertIn('&lt;img src=x onerror=x&gt;', page)

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for rendered JavaScript checks')
    def test_rendered_javascript_parses_and_winner_escapes_hostile_text(self):
        self.override('fr', {'🎉 Winner': '</script><b>Label</b>'})
        page = self.client.get('/?lang=fr').get_data(as_text=True)
        scripts = re.findall(r'<script>(.*?)</script>', page, re.S)
        self.assertGreaterEqual(len(scripts), 2)
        for index, script in enumerate(scripts):
            filename = self.directory / f'script-{index}.js'
            filename.write_text(script)
            subprocess.run(['node', '--check', str(filename)], check=True, capture_output=True, text=True)
        main = next(script for script in scripts if 'function showWinner' in script)
        # The escape function contains semicolons in entity strings; copy its full line.
        esc = next(line for line in main.splitlines() if 'const esc =' in line)
        winner = re.search(r'        function showWinner\(winner, label\) \{.*?\n        \}', main, re.S).group(0)
        harness = '''const elements = {'winner-display': {style:{}}, 'spin-btn': {style:{}}};
const document = {getElementById: id => elements[id]};
const tr = key => key;
function fireConfetti() {}
'''+esc+'\n'+winner+'''
showWinner('<img src=x onerror=boom()>', '<svg onload=boom()>');
console.log(elements['winner-display'].innerHTML);
'''
        output = subprocess.check_output(['node', '-e', harness], text=True)
        self.assertNotIn('<img', output)
        self.assertNotIn('<svg', output)
        self.assertIn('&lt;img', output)
        self.assertIn('<strong>', output)

    def test_catalog_rejects_non_string_values(self):
        self.override('fr', {'bad': ['nested']})
        with self.assertRaisesRegex(ValueError, 'strings to strings'):
            i18n.catalog('fr', self.directory)


if __name__ == '__main__':
    unittest.main()
