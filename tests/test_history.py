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


LEGACY_USERS = ['Alex', 'Sam', 'Jordan']


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.config_patch = patch.multiple(lunch, OPTIONS=['Pizza', 'Salad', 'Sandwiches'],
                                           SETTINGS=dict(DEFAULTS, users=LEGACY_USERS),
                                           FIGURE_IT_OUT='Figure it out 🗣️', FIGURE_IT_OUT_WEIGHT=0.1)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        self.temp = tempfile.TemporaryDirectory()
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

    def join(self, name='Alex', client=None):
        client = client or self.client
        return client.post('/join', data={} if name is None else {'name': name})

    def vote(self, options=None, client=None, **extra):
        client = client or self.client
        return client.post('/vote', data={'options': options or [], **extra})

    def voter_id(self, name='Alex'):
        return next(voter for voter, label in self.state()['names'].items() if label == name)

    def state(self):
        return self.client.get('/state.json').get_json()

    def stats(self, period='all'):
        return summarize(lunch.get_store().records(), self.today, period, lunch.PASS, lunch.FIGURE_IT_OUT)

    def test_empty_reads_do_not_create_days(self):
        self.assertEqual(self.client.get('/').status_code, 200)
        with patch.object(lunch.menus, 'get_menus', return_value={}):
            self.assertEqual(self.client.get('/menus.json').status_code, 200)
        self.assertEqual(self.state()['winner'], None)
        self.assertEqual(self.state()['users'], [])
        self.assertEqual(lunch.get_store().records(), [])
        self.assertEqual(self.stats()['participation'], 0)
        page = self.client.get('/history').get_data(as_text=True)
        self.assertIn('Tracking starts when someone joins or spins the wheel.', page)
        self.assertIn('The ledger is waiting', page)
        self.vote(options=['unknown', lunch.PASS, lunch.FIGURE_IT_OUT])
        self.vote(user='Alex', options=['Pizza'])
        self.assertEqual(lunch.get_store().records(), [])
        self.assertIsNone(self.client.get_cookie('cavevote_browser'))
        self.assertEqual(self.client.get('/history?period=bad').status_code, 400)

    def test_revote_pass_custom_and_deduplication(self):
        self.join()
        voter = self.voter_id()
        self.vote(options=['Pizza', 'Pizza', 'Salad'])
        self.assertEqual(self.stats()['selections'], 2)
        self.vote(options=['Sandwiches'], custom_option='Custom Cafe')
        self.assertEqual(self.stats()['selections'], 2)
        self.assertEqual(self.stats()['responses'], 1)
        self.assertEqual(self.state()['votes'][voter], ['Sandwiches', 'Custom Cafe'])
        self.vote(**{'pass': '1'})
        self.assertEqual(self.stats()['selections'], 0)
        self.assertEqual(self.stats()['passes'], 1)
        self.assertEqual(self.stats()['responses'], 1)
        self.assertEqual(self.state()['votes'][voter], [])
        self.assertTrue(self.state()['passed'][voter])
        self.vote(options=['Salad'])
        self.assertEqual(self.stats()['passes'], 0)
        self.assertEqual(self.stats()['selections'], 1)

    def test_explicit_join_tracks_distinct_browsers_with_the_same_name(self):
        other = lunch.app.test_client()
        page = self.client.get('/').get_data(as_text=True)
        self.assertRegex(page, r'action=["\']/join["\']')
        self.assertNotRegex(page, r'action=["\']/vote["\']')
        self.join('  Alex  ')
        first = self.voter_id()
        page = self.client.get('/').get_data(as_text=True)
        self.assertRegex(page, r'action=["\']/vote["\']')
        self.assertFalse(self.state()['all_voted'])
        self.join('Alex', other)
        state = self.state()
        self.assertEqual(len(state['users']), 2)
        second, = set(state['users']) - {first}
        self.assertEqual(set(state['names']), {first, second})
        self.assertEqual(len(set(state['names'].values())), 2)
        self.assertTrue(all(label.startswith('Alex') for label in state['names'].values()))
        self.assertEqual(list(state['status'].values()).count(False), 2)
        self.join('Ignored on return')
        self.assertEqual(self.state()['names'], state['names'])
        self.vote(options=['Pizza'], user=second)
        state = self.state()
        self.assertEqual(state['votes'], {first: ['Pizza'], second: []})
        self.assertEqual(list(state['status'].values()).count(False), 1)
        self.assertFalse(state['all_voted'])
        self.vote(client=other, **{'pass': '1'})
        self.assertTrue(self.state()['all_voted'])
        self.assertEqual(self.stats()['responses'], 2)
        self.assertEqual(len(self.stats()['people']), 2)

    def test_rename_keeps_ballot_identity_and_preserves_locked_day_labels(self):
        self.join()
        voter = self.voter_id()
        self.vote(options=['Pizza'])
        self.client.post('/rename', data={'name': 'Morgan'})
        self.assertEqual(self.voter_id('Morgan'), voter)
        self.assertEqual(self.state()['votes'][voter], ['Pizza'])
        self.vote(options=['Salad'])
        self.assertEqual(self.state()['votes'][voter], ['Salad'])
        self.client.post('/spin')
        page = self.client.get('/').get_data(as_text=True)
        self.assertRegex(page, r'action=["\']/rename["\']')
        self.client.post('/rename', data={'name': 'Taylor'})
        self.assertEqual(self.state()['names'][voter], 'Morgan')
        self.assertEqual(self.stats()['people'][0]['name'], 'Morgan')
        self.today += timedelta(days=1)
        self.assertEqual(self.state()['users'], [])
        self.client.post('/rename', data={'name': 'Jordan'})
        self.vote(options=['Pizza'])
        self.assertEqual(self.state()['users'], [])
        self.assertEqual(self.stats()['recorded_days'], 1)
        self.assertNotIn('Jordan', self.client.get('/history').get_data(as_text=True))
        renewed = self.join(None)
        self.assertIn('cavevote_browser=', renewed.headers.get('Set-Cookie', ''))
        self.assertEqual(self.voter_id('Jordan'), voter)
        self.vote(options=['Pizza'])
        self.assertEqual(len(self.stats()['people']), 1)
        self.assertEqual(self.stats()['people'][0]['name'], 'Jordan')
        self.assertEqual(self.stats()['people'][0]['responses'], 2)
        self.assertEqual([day['ballots'][0]['user'] for day in self.stats()['days']], ['Jordan', 'Morgan'])
        self.assertIn('Jordan', self.client.get('/history').get_data(as_text=True))

    def test_day_after_locked_rename_uses_new_name_on_join(self):
        self.join()
        voter = self.voter_id()
        self.vote(options=['Pizza'])
        self.client.post('/spin')
        self.client.post('/rename', data={'name': 'Morgan'})
        self.assertEqual(self.state()['names'][voter], 'Alex')
        self.today += timedelta(days=1)
        self.join(None)
        self.assertEqual(self.voter_id('Morgan'), voter)

    def test_names_are_validated_and_escaped(self):
        for name in (None, '', '   ', 'x' * 51, 'Alex\nSmith', 'Alex\x00Smith'):
            with self.subTest(name=name):
                self.assertEqual(self.join(name).status_code, 400)
                self.assertEqual(self.state()['users'], [])
                self.assertIsNone(self.client.get_cookie('cavevote_browser'))
        name = '<b>Alex</b>'
        self.join(name)
        voter = self.voter_id(name)
        self.assertEqual(self.client.post('/rename', data={'name': 'x' * 51}).status_code, 400)
        self.assertEqual(self.state()['names'][voter], name)
        self.vote(options=['Pizza'])
        for url in ('/', '/history'):
            page = self.client.get(url).get_data(as_text=True)
            self.assertNotIn(name, page)
            self.assertIn('&lt;b&gt;Alex&lt;/b&gt;', page)

    def test_cookie_is_private_and_unknown_cookie_cannot_claim_a_profile(self):
        self.client.set_cookie('cavevote_browser', 'forged-credential')
        self.vote(options=['Pizza'])
        self.client.post('/rename', data={'name': 'Alex'})
        self.assertEqual(self.state()['users'], [])
        response = self.client.post('/join', data={'name': 'Alex'}, base_url='https://localhost')
        cookie = self.client.get_cookie('cavevote_browser')
        self.assertNotEqual(cookie.value, 'forged-credential')
        self.assertTrue(cookie.http_only)
        self.assertEqual(cookie.same_site, 'Lax')
        self.assertTrue(cookie.secure)
        self.assertEqual(cookie.max_age, 365 * 24 * 60 * 60)
        voter = self.voter_id()
        self.assertNotEqual(cookie.value, voter)
        self.assertNotIn(cookie.value, response.get_data(as_text=True))
        self.vote(options=['Pizza'])
        for client in (self.client, lunch.app.test_client()):
            for url in ('/', '/state.json', '/history'):
                with self.subTest(url=url):
                    self.assertNotIn(cookie.value, client.get(url).get_data(as_text=True))
        self.today += timedelta(days=1)
        self.assertEqual(self.state()['users'], [])
        returning = self.client.post('/join', base_url='https://localhost')
        self.assertIn('Max-Age=', returning.headers.get('Set-Cookie', ''))
        self.assertEqual(self.client.get_cookie('cavevote_browser').value, cookie.value)
        self.assertEqual(self.state()['users'], [voter])

    def test_unconfirmed_spin_checks_for_new_pending_voters(self):
        lunch.get_store().update(self.today, LEGACY_USERS, lunch.OPTIONS,
                                 lambda record: record['votes'].update(Alex=['Pizza']))
        self.assertTrue(self.state()['all_voted'])
        other = lunch.app.test_client()
        self.join('Taylor', other)
        with patch.object(lunch.random, 'choices') as draw:
            response = self.client.post('/spin')
            self.assertEqual(response.status_code, 409)
            self.assertIsNotNone(response.get_json())
            self.assertIsNone(response.get_json().get('winner'))
            draw.assert_not_called()
        self.assertIsNone(self.state()['winner'])
        self.assertEqual(self.stats()['spins'], 0)
        self.vote(client=other, options=['Pizza'])
        state = self.state()
        self.assertEqual(state['votes'][self.voter_id('Taylor')], ['Pizza'])
        self.assertTrue(state['all_voted'])
        response = self.client.post('/spin')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['winner'], 'Pizza')

    def test_spin_returns_committed_wheel_and_lobby_after_stale_poll(self):
        self.join()
        self.vote(**{'pass': '1'})
        stale = self.state()
        self.assertTrue(stale['all_voted'])
        self.assertNotIn('Late Cafe', stale['wheel_options'])

        other = lunch.app.test_client()
        self.join('Sam', other)
        self.assertEqual(self.client.post('/spin').status_code, 409)
        self.vote(client=other, custom_option='Late Cafe')

        response = self.client.post('/spin', data={'confirm': '1'})
        self.assertEqual(response.status_code, 200)
        committed = response.get_json()
        self.assertEqual(committed, self.state())
        self.assertEqual(committed['winner'], 'Late Cafe')
        self.assertEqual(committed['wheel_options'], ['Late Cafe'])
        sam = self.voter_id('Sam')
        self.assertNotIn(sam, stale['users'])
        self.assertEqual(committed['votes'][sam], ['Late Cafe'])
        for client in (self.client, other):
            token = client.get_cookie(lunch.BROWSER_COOKIE).value
            self.assertNotIn(token, response.get_data(as_text=True))

    def test_spin_is_durable_and_locks_votes(self):
        other = lunch.app.test_client()
        self.join()
        self.join('Sam', other)
        alex, sam = self.voter_id(), self.voter_id('Sam')
        self.vote(options=['Pizza'])
        self.assertFalse(self.state()['all_voted'])
        response = self.client.post('/spin', data={'confirm': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['winner'], 'Pizza')
        self.vote(client=other, options=['Salad'])
        self.join('Taylor', lunch.app.test_client())
        self.assertEqual(self.state()['votes'][sam], [])
        self.assertCountEqual(self.state()['users'], [alex, sam])
        with patch.object(lunch.random, 'choices', side_effect=AssertionError('redrew winner')):
            self.assertEqual(self.client.post('/spin').get_json()['winner'], 'Pizza')
        self.assertEqual(self.stats()['spins'], 1)
        self.assertEqual(self.stats()['restaurants'][0], {'name': 'Pizza', 'votes': 1, 'wins': 1})
        # A separate Python process must restore both ballots and the chosen winner.
        code = '''import json
from datetime import date
import app
state = app.get_store().current(date(2026, 11, 11), [], app.OPTIONS)
print(json.dumps({'winner': state['winner'], 'votes': state['votes']}))'''
        restored = json.loads(subprocess.check_output(
            [sys.executable, '-c', code],
            env={**os.environ, 'CAVEVOTE_DATABASE': self.path, 'CAVEVOTE_CONFIG': 'config.example.json'},
            text=True,
        ))
        self.assertEqual(restored['winner'], 'Pizza')
        self.assertEqual(restored['votes'][alex], ['Pizza'])

    def test_rollover_retains_unspun_and_spun_and_skips_empty_days(self):
        self.join()
        self.vote(options=['Salad'])
        self.today += timedelta(days=1)
        self.assertEqual(self.state()['users'], [])
        self.join(None)
        self.vote(options=['Sandwiches'])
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
                self.join(user, client)
                return self.vote(options=['Pizza', 'Salad'], client=client).status_code
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertTrue(all(code == 302 for code in pool.map(cast, LEGACY_USERS)))
        self.assertEqual(self.stats()['responses'], len(LEGACY_USERS))
        self.assertEqual(self.stats()['selections'], 2 * len(LEGACY_USERS))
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
        source = {'date': 'November 11, 2026', 'users': LEGACY_USERS,
                  'options': lunch.OPTIONS + ['Custom Cafe'],
                  'votes': {'Alex': ['Pizza', 'Pizza', 'Custom Cafe']},
                  'passed': {'Jordan': True}, 'winner': lunch.FIGURE_IT_OUT}
        store = lunch.get_store()
        self.assertTrue(store.import_snapshot(source, LEGACY_USERS, lunch.OPTIONS, lunch.PASS))
        source['winner'] = 'Pizza'
        self.assertFalse(store.import_snapshot(source, LEGACY_USERS, lunch.OPTIONS, lunch.PASS))
        state = self.state()
        self.assertEqual(state['winner'], lunch.FIGURE_IT_OUT)
        self.assertCountEqual(state['names'].values(), ['Alex', 'Jordan'])
        self.assertTrue(state['passed'][self.voter_id('Jordan')])
        self.assertEqual(state['votes'][self.voter_id()], ['Pizza', 'Custom Cafe'])
        self.assertTrue(state['all_voted'])
        self.assertIn('Custom Cafe', state['options'])
        self.assertEqual(self.stats()['passes'], 1)
        self.assertEqual(self.stats()['special'], 1)

    def test_current_legacy_ballot_cannot_be_claimed_by_typing_its_name(self):
        store = lunch.get_store()
        store.update(self.today, LEGACY_USERS, lunch.OPTIONS,
                     lambda record: record['votes'].update(Alex=['Pizza'], Jordan=[lunch.PASS]))
        original = self.state()
        self.assertCountEqual(original['names'].values(), ['Alex', 'Jordan'])
        self.assertTrue(original['all_voted'])
        self.assertEqual(self.stats()['eligible'], 3)
        alex = self.voter_id()
        self.join('Alex')
        newcomer, = set(self.state()['users']) - set(original['users'])
        self.assertFalse(self.state()['all_voted'])
        self.vote(options=['Salad'], user=alex)
        state = self.state()
        self.assertTrue(state['all_voted'])
        self.assertEqual(state['votes'][alex], ['Pizza'])
        self.assertEqual(state['votes'][newcomer], ['Salad'])
        self.assertEqual(len(self.stats()['people']), 4)
        self.assertEqual(self.stats()['eligible'], 4)

    def test_history_merges_disjoint_legacy_and_browser_rows(self):
        store = lunch.get_store()
        legacy_day = self.today - timedelta(days=1)
        store.update(legacy_day, ['Alex'], lunch.OPTIONS,
                     lambda record: record['votes'].update(Alex=['Pizza']))
        self.join()
        self.vote(**{'pass': '1'})
        records = store.records()

        stats = self.stats()
        self.assertEqual(stats['people'], [{'name': 'Alex', 'responses': 2, 'passes': 1, 'eligible': 2}])
        self.assertEqual((stats['responses'], stats['passes'], stats['eligible']), (2, 1, 2))
        self.assertEqual(stats['restaurants'], [{'name': 'Pizza', 'votes': 1, 'wins': 0}])
        self.assertEqual([day['ballots'] for day in stats['days']], [
            [{'user': 'Alex', 'picks': [], 'passed': True}],
            [{'user': 'Alex', 'picks': ['Pizza'], 'passed': False}],
        ])
        self.assertEqual(store.records(), records)

    def test_history_keeps_ambiguous_names_separate_across_days(self):
        self.join('Alex', lunch.app.test_client())
        self.today += timedelta(days=7)
        lunch.get_store().update(self.today, ['Alex'], lunch.OPTIONS,
                                 lambda record: record['votes'].update(Alex=['Pizza']))
        self.today += timedelta(days=1)
        self.join()
        self.vote(**{'pass': '1'})

        self.assertEqual(self.stats()['people'], [
            {'name': 'Alex', 'responses': 1, 'passes': 1, 'eligible': 1},
            {'name': 'Alex', 'responses': 1, 'passes': 0, 'eligible': 1},
            {'name': 'Alex', 'responses': 0, 'passes': 0, 'eligible': 1},
        ])
        self.assertEqual(self.stats('7')['people'], [{'name': 'Alex', 'responses': 2, 'passes': 1, 'eligible': 2}])

    def test_history_counts_same_day_nonresponses_when_checking_for_overlap(self):
        store = lunch.get_store()
        store.update(self.today, ['Alex', 'Sam'], lunch.OPTIONS,
                     lambda record: record['votes'].update(Sam=['Pizza']))
        self.join()

        self.assertEqual(self.stats()['people'], [
            {'name': 'Sam', 'responses': 1, 'passes': 0, 'eligible': 1},
            {'name': 'Alex', 'responses': 0, 'passes': 0, 'eligible': 1},
            {'name': 'Alex', 'responses': 0, 'passes': 0, 'eligible': 1},
        ])

    def test_history_escapes_custom_options_and_navigation_keeps_theme(self):
        self.join()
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

    def test_option_changes_preserve_ballots_and_allow_joined_members_to_vote(self):
        other = lunch.app.test_client()
        self.join()
        alex = self.voter_id()
        self.vote(options=['Pizza'])
        stored_before = lunch.get_store().records()[0]
        with patch.object(lunch, 'OPTIONS', ['Soup']):
            state = self.state()
            self.assertEqual(state['users'], [alex])
            self.assertIn('Soup', state['options'])
            self.assertIn('Pizza', state['options'])
            self.assertEqual(self.client.get('/').status_code, 200)
            # Reading with a changed configuration does not rewrite historical data.
            self.assertEqual(lunch.get_store().records()[0], stored_before)
            self.join('Taylor', other)
            taylor = self.voter_id('Taylor')
            self.vote(client=other, options=['Soup'])
            saved = lunch.get_store().records()[0]
            self.assertEqual(saved['votes'][alex], ['Pizza'])
            self.assertEqual(saved['votes'][taylor], ['Soup'])
            self.assertCountEqual(saved['users'], [alex, taylor])
            self.today += timedelta(days=1)
            state = self.state()
            self.assertEqual(state['options'], ['Soup'])
            self.assertEqual(state['users'], [])

    def test_original_wheel_rules(self):
        record = HistoryStore.empty(self.today, LEGACY_USERS, lunch.OPTIONS)
        self.assertEqual(lunch.get_wheel(record), ([lunch.FIGURE_IT_OUT], [0.1]))
        record['votes']['Alex'] = ['Pizza', 'Salad']
        self.assertEqual(lunch.get_wheel(record), (['Pizza', 'Salad', lunch.FIGURE_IT_OUT], [1, 1, 0.1]))
        record['votes']['Jordan'] = ['Pizza']
        self.assertEqual(lunch.get_wheel(record), (['Pizza'], [1]))


if __name__ == '__main__':
    unittest.main()
