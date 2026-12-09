import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import patch

import app as lunch
from history_store import HistoryStore, summarize
from settings import DEFAULTS


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.config_patch = patch.multiple(lunch, USERS=['Alex', 'Sam', 'Jordan'], OPTIONS=['Pizza', 'Salad', 'Sandwiches'],
                                           SETTINGS=dict(DEFAULTS), FIGURE_IT_OUT='Figure it out 🗣️', FIGURE_IT_OUT_WEIGHT=0.1)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.config_file = Path(self.temp.name) / 'config.json'
        self.config_file.write_text(json.dumps({'users': lunch.USERS, 'options': lunch.OPTIONS}))
        self.path = str(Path(self.temp.name) / 'lunch.sqlite3')
        lunch.app.config.update(TESTING=True, CAVEVOTE_DATABASE=self.path)
        self.client = lunch.app.test_client()
        self.today = date(2026, 11, 11)
        class Clock(date):
            @classmethod
            def today(cls):
                return self.today
        self.clock = patch.object(lunch, 'date', Clock)
        self.clock.start()

    def tearDown(self):
        self.clock.stop()
        lunch.app.config.pop('CAVEVOTE_DATABASE', None)
        self.temp.cleanup()

    def vote(self, user='Alex', options=None, **extra):
        return self.client.post('/vote', data={'user': user, 'options': options or [], **extra})

    def state(self):
        return self.client.get('/state.json').get_json()

    def stats(self, period='all'):
        return summarize(lunch.get_store().records(), self.today, period, lunch.PASS, lunch.FIGURE_IT_OUT)

    def test_empty_reads_do_not_create_days(self):
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.state()['winner'], None)
        self.assertEqual(lunch.get_store().records(), [])
        self.assertEqual(self.stats()['participation'], 0)
        page = self.client.get('/history').get_data(as_text=True)
        self.assertIn('Tracking starts with your next vote or spin', page)
        self.assertIn('The ledger is waiting', page)
        self.vote(options=['unknown', lunch.PASS, lunch.FIGURE_IT_OUT])
        self.vote(user='not a voter', options=['Pizza'])
        self.assertEqual(lunch.get_store().records(), [])
        self.assertEqual(self.client.get('/history?period=bad').status_code, 400)

    def test_revote_pass_custom_and_deduplication(self):
        self.vote(options=['Pizza', 'Pizza', 'Salad'])
        self.assertEqual(self.stats()['selections'], 2)
        self.vote(options=['Sandwiches'], custom_option='Custom Cafe')
        self.assertEqual(self.stats()['selections'], 2)
        self.assertEqual(self.stats()['responses'], 1)
        self.assertEqual(self.state()['votes']['Alex'], ['Sandwiches', 'Custom Cafe'])
        self.vote(**{'pass': '1'})
        self.assertEqual(self.stats()['selections'], 0)
        self.assertEqual(self.stats()['passes'], 1)
        self.assertEqual(self.stats()['responses'], 1)
        self.assertEqual(self.state()['votes']['Alex'], [])
        self.assertTrue(self.state()['passed']['Alex'])
        self.vote(options=['Salad'])
        self.assertEqual(self.stats()['passes'], 0)
        self.assertEqual(self.stats()['selections'], 1)

    def test_spin_is_durable_and_locks_votes(self):
        self.vote(options=['Pizza'])
        self.assertEqual(self.client.post('/spin').get_json()['winner'], 'Pizza')
        self.vote(user='Sam', options=['Salad'])
        self.assertEqual(self.state()['votes']['Sam'], [])
        with patch.object(lunch.random, 'choices', side_effect=AssertionError('redrew winner')):
            self.assertEqual(self.client.post('/spin').get_json()['winner'], 'Pizza')
        self.assertEqual(self.stats()['spins'], 1)
        self.assertEqual(self.stats()['restaurants'][0], {'name': 'Pizza', 'votes': 1, 'wins': 1})
        # A separate Python process must restore both ballots and the chosen winner.
        code = '''import json
from datetime import date
import app
state = app.get_store().current(date(2026, 11, 11), app.USERS, app.OPTIONS)
print(json.dumps({'winner': state['winner'], 'votes': state['votes']}))'''
        restored = json.loads(subprocess.check_output([sys.executable, '-c', code], env={**os.environ, 'CAVEVOTE_DATABASE': self.path, 'CAVEVOTE_CONFIG': str(self.config_file)}, text=True))
        self.assertEqual(restored['winner'], 'Pizza')
        self.assertEqual(restored['votes']['Alex'], ['Pizza'])

    def test_rollover_retains_unspun_and_spun_and_skips_empty_days(self):
        self.vote(options=['Salad'])
        self.today += timedelta(days=1)
        self.assertEqual(self.state()['votes']['Alex'], [])
        self.vote(user='Jordan', options=['Sandwiches'])
        self.client.post('/spin')
        self.today += timedelta(days=3)
        self.assertIsNone(self.state()['winner'])
        self.assertEqual(len(lunch.get_store().records()), 2)
        self.assertEqual([d['winner'] for d in self.stats()['days']], ['Sandwiches', None])
        page = self.client.get('/history').get_data(as_text=True)
        self.assertIn('Wheel not spun', page)
        self.assertLess(page.index('datetime="2026-11-12"'), page.index('datetime="2026-11-11"'))

    def test_ranges_current_day_and_saved_roster(self):
        for offset in (30, 29, 7, 6, 0):
            day = self.today - timedelta(days=offset)
            lunch.get_store().update(day, ['Alex', 'Sam'], lunch.OPTIONS,
                                     lambda record: record['votes'].update(Alex=['Pizza']))
        self.assertEqual(self.stats('7')['recorded_days'], 2)
        self.assertEqual(self.stats('30')['recorded_days'], 4)
        self.assertEqual(self.stats('all')['recorded_days'], 5)
        self.assertEqual(self.stats('all')['participation'], 50)
        page = self.client.get('/history?period=7').get_data(as_text=True)
        self.assertIn('Today · in progress', page)
        self.assertIn('Voting open · wheel not spun', page)
        self.today += timedelta(days=31)
        self.assertIn('No lunches in this period', self.client.get('/history').get_data(as_text=True))

    def test_figure_it_out_not_a_restaurant_win(self):
        self.assertEqual(self.client.post('/spin').get_json()['winner'], lunch.FIGURE_IT_OUT)
        stats = self.stats()
        self.assertEqual((stats['spins'], stats['special'], stats['recorded_days']), (1, 1, 1))
        self.assertEqual(stats['restaurants'], [])
        self.assertIn('No restaurant wins in this period', self.client.get('/history').get_data(as_text=True))

    def test_concurrent_votes_and_spins(self):
        def cast(user):
            with lunch.app.test_client() as client:
                return client.post('/vote', data={'user': user, 'options': ['Pizza', 'Salad']}).status_code
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertTrue(all(code == 302 for code in pool.map(cast, lunch.USERS)))
        self.assertEqual(self.stats()['responses'], len(lunch.USERS))
        self.assertEqual(self.stats()['selections'], 2 * len(lunch.USERS))
        def spin(_):
            with lunch.app.test_client() as client:
                return client.post('/spin').get_json()['winner']
        with patch.object(lunch.random, 'choices', return_value=['Salad']) as draw:
            with ThreadPoolExecutor(max_workers=8) as pool:
                winners = list(pool.map(spin, range(16)))
            self.assertEqual(draw.call_count, 1)
        self.assertEqual(set(winners), {'Salad'})
        self.assertEqual(self.stats()['spins'], 1)

    def test_import_preserves_legacy_snapshot_and_never_overwrites(self):
        source = {'date': 'November 11, 2026', 'users': lunch.USERS,
                  'options': lunch.OPTIONS + ['Custom Cafe'],
                  'votes': {'Alex': ['Pizza', 'Pizza', 'Custom Cafe']},
                  'passed': {'Jordan': True}, 'winner': lunch.FIGURE_IT_OUT}
        store = lunch.get_store()
        self.assertTrue(store.import_snapshot(source, lunch.USERS, lunch.OPTIONS, lunch.PASS))
        source['winner'] = 'Pizza'
        self.assertFalse(store.import_snapshot(source, lunch.USERS, lunch.OPTIONS, lunch.PASS))
        state = self.state()
        self.assertEqual(state['winner'], lunch.FIGURE_IT_OUT)
        self.assertTrue(state['passed']['Jordan'])
        self.assertEqual(state['votes']['Alex'], ['Pizza', 'Custom Cafe'])
        self.assertIn('Custom Cafe', state['options'])
        self.assertEqual(self.stats()['passes'], 1)
        self.assertEqual(self.stats()['special'], 1)

    def test_history_escapes_custom_options_and_navigation_keeps_theme(self):
        self.vote(custom_option='<script>alert(1)</script>')
        page = self.client.get('/history?theme=autumn').get_data(as_text=True)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', page)
        self.assertNotIn('<script>alert(1)</script>', page)
        self.assertIn('/theme/autumn/theme.css', page)
        self.assertIn('/?theme=autumn', page)
        main = self.client.get('/?theme=autumn').get_data(as_text=True)
        self.assertIn('/history?theme=autumn', main)
        self.assertIn('setInterval(poll, 2000)', main)
        with patch.object(lunch.menus, 'get_menus', return_value={'Pizza': []}) as menus:
            self.assertEqual(self.client.get('/menus.json?lang=en').get_json(), {'Pizza': []})
            menus.assert_called_once_with(lang='en')
        self.assertEqual(self.client.get('/wheel').status_code, 302)

    def test_roster_changes_preserve_ballots_and_add_new_members(self):
        self.vote(options=['Pizza'])
        stored_before = lunch.get_store().records()[0]
        with patch.object(lunch, 'USERS', ['Sam', 'Taylor']), patch.object(lunch, 'OPTIONS', ['Soup']):
            state = self.state()
            self.assertEqual(state['users'], ['Sam', 'Taylor'])
            self.assertEqual(state['votes']['Taylor'], [])
            self.assertIn('Soup', state['options'])
            self.assertIn('Pizza', state['options'])
            self.assertEqual(self.client.get('/').status_code, 200)
            # Reading with a changed configuration does not rewrite historical data.
            self.assertEqual(lunch.get_store().records()[0], stored_before)
            self.vote(user='Taylor', options=['Soup'])
            saved = lunch.get_store().records()[0]
            self.assertEqual(saved['votes']['Alex'], ['Pizza'])
            self.assertEqual(saved['votes']['Taylor'], ['Soup'])
            self.assertIn('Alex', saved['users'])
            self.assertIn('Taylor', saved['users'])
            self.today += timedelta(days=1)
            state = self.state()
            self.assertEqual(state['options'], ['Soup'])
            self.assertEqual(state['users'], ['Sam', 'Taylor'])

    def test_original_wheel_rules(self):
        record = HistoryStore.empty(self.today, lunch.USERS, lunch.OPTIONS)
        self.assertEqual(lunch.get_wheel(record), ([lunch.FIGURE_IT_OUT], [0.1]))
        record['votes']['Alex'] = ['Pizza', 'Salad']
        self.assertEqual(lunch.get_wheel(record), (['Pizza', 'Salad', lunch.FIGURE_IT_OUT], [1, 1, 0.1]))
        record['votes']['Jordan'] = ['Pizza']
        self.assertEqual(lunch.get_wheel(record), (['Pizza'], [1]))


if __name__ == '__main__':
    unittest.main()
