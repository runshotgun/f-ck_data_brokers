"""Who you are and where you live: the details a letter carries and the setup that asks for them."""

import contextlib
import io
import json
from pathlib import Path
from unittest import mock

from fuck_data_brokers import commands, errors, laws, mcp_server, pages, person, replies, storage, templates, tracker

from .support import FdbCase


def mcp_call(tool, **args):
    """One tool call the way an AI makes it: the state is read from and saved to disk, as in real use."""
    result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']
    return json.loads(result['content'][0]['text']), result['isError']


class ProfileTests(FdbCase):
    def test_profile_rejects_nonsense_and_keeps_only_the_minimum(self):
        for name, email, place in [('  ', 'avery@example.com', 'california'), (None, 'avery@example.com', 'other'), ('-', 'avery@example.com', 'other'), ('42', 'avery@example.com', 'other'),
                                   ('Avery Exampleton', 'nope', 'california'), ('Avery Exampleton', 'avery@example.com', 'mars')]:
            with self.assertRaises(errors.Oops):
                person.set_profile(self.state, name, email, '', '', '', place)
        profile = person.set_profile(self.state, '  Avery   Exampleton ', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        self.assertEqual(profile['name'], 'Avery Exampleton')
        self.assertEqual(sorted(profile), ['city', 'country', 'email', 'name', 'place', 'region'], 'no street, birthday or ID is ever stored')
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'california', 'nope')
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'california', 'avery@example.com')
        both = person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', 'avery.other@example.com')
        self.assertEqual(both['email2'], 'avery.other@example.com')
        self.assertIn('Other email address: avery.other@example.com', '\n'.join(templates.details(both)))
        self.assertEqual(person.own_emails(both), ['avery@example.com', 'avery.other@example.com'])
        cleared = person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', '')
        self.assertNotIn('email2', cleared)

    def test_new_details_reach_every_letter_that_has_not_gone_out(self):
        # Issue #52: someone moving to a new mailbox had hundreds of letters already written with the old one.
        self.person()
        first = tracker.prepare(self.state, 3)
        tracker.mark_sent(self.state, [first[0]['ref']])
        gone = dict(self.state['requests'][first[0]['ref']])
        storage.save(self.state)
        result, _ = mcp_call('fdb_setup', name='Avery Exampleton', email='avery.new@example.net', email2='avery@example.com', city='Newtown', place='california')
        self.state = storage.load()
        self.assertEqual(sorted(result['rewritten']), sorted(r['ref'] for r in first[1:]))
        for ref in result['rewritten']:
            request = self.state['requests'][ref]
            self.assertIn('Email address: avery.new@example.net', request['body'])
            self.assertIn('Other email address: avery@example.com', request['body'])
            self.assertNotIn('Sampleville', request['body'])
            self.assertIn('avery.new@example.net', Path(request['draft']).read_text(encoding='utf-8'), 'the .eml draft too')
        self.assertEqual(self.state['requests'][first[0]['ref']]['body'], gone['body'], 'a letter that went out is history')
        again, _ = mcp_call('fdb_setup', name='Avery Exampleton', email='avery.new@example.net', email2='avery@example.com', city='Newtown', place='california')
        self.assertEqual(again['rewritten'], [], 'the same details change nothing')

    def test_the_form_waiting_after_a_bounce_takes_new_details_but_a_form_after_a_sent_letter_keeps_its_history(self):
        self.person()
        bounced, answered = tracker.prepare(self.state, 2)
        bounced.update(state='form', via='form', body=templates.form_text(self.state['profile'], bounced['law'], bounced['ref']))
        tracker.mark_sent(self.state, [answered['ref']])
        answered.update(state='form', via='form', body=templates.form_text(self.state['profile'], answered['law'], answered['ref']))
        kept = answered['body']
        storage.save(self.state)
        result, _ = mcp_call('fdb_setup', name='Avery Q. Exampleton', email='avery@example.com', place='california')
        self.assertEqual(result['rewritten'], [bounced['ref']])
        self.state = storage.load()
        self.assertIn('Avery Q. Exampleton', self.state['requests'][bounced['ref']]['body'], 'a form text carries the name')
        self.assertEqual(self.state['requests'][answered['ref']]['body'], kept)

    def test_moving_rewrites_waiting_letters_under_the_new_law_and_drops_brokers_that_hold_no_one_there(self):
        self.person()
        made = tracker.prepare(self.state, 2)
        local = made[1]['broker']
        self.state['brokers'][local]['only'] = ['california']
        storage.save(self.state)
        mcp_call('fdb_setup', name='Avery Exampleton', email='avery@example.com', place='uk')
        self.state = storage.load()
        request = self.state['requests'][made[0]['ref']]
        self.assertEqual(request['law'], person.law_of(self.state))
        self.assertIn(laws.LAW_TEXT[request['law']], request['body'])
        self.assertNotIn(made[1]['ref'], self.state['requests'], 'a draft to a California-only broker is dropped once you live elsewhere')

    def test_legal_names_can_be_written_without_spaces(self):
        for name in ('Avery', '示例'):
            with self.subTest(name=name):
                profile = person.set_profile(self.state, name, 'person@example.com', '', '', '', 'other')
                self.assertEqual(profile['name'], name)
                self.assertIn('  Full legal name: ' + name, templates.details(profile))

    def test_more_than_brokers_lists_only_steps_for_where_the_person_lives_each_with_its_official_page(self):
        seen = set()
        for place in laws.PLACES:
            person.set_profile(self.state, 'Sample Person', 'sample@example.com', 'Town', '', '', place)
            steps = person.more(self.state)
            seen.update(steps)
            self.assertTrue(all('https://' in step for step in steps), place)
            self.assertEqual(bool(steps), place in laws.US_PLACES or place in (
                'canada_other', 'quebec', 'eu', 'uk', 'australia', 'new_zealand', 'india', 'turkey',
                'south_korea', 'singapore', 'hong_kong', 'taiwan'), place)
        self.assertEqual(len(seen), len(person.MORE))
        self.assertTrue(all(place in laws.PLACES for places, _ in person.MORE for place in places))
        person.set_profile(self.state, 'Sample Person', 'sample@example.com', 'Town', '', '', 'uk')
        self.assertTrue(all('Do Not Call' not in step and 'credit' not in step.lower() for step in person.more(self.state)))

    def test_international_setup_keeps_location_optional_and_jurisdiction_explicit(self):
        for country, region_label, region in (
            ('U.K.', 'County or local area', 'Norfolk'),
            ('Canada', 'Province or territory', 'Québec'),
            ('Australia', 'State or territory', 'Victoria'),
            ('日本', 'Prefecture', '東京都'),
            ('Singapore', 'County, province, state or other region', ''),
        ):
            with self.subTest(country=country):
                state = {}
                prompts = []
                answers = iter(['Example Person', '', 'tester@example.org', '', '', country, '', region, 'other'])

                def respond(prompt):
                    prompts.append(prompt)
                    return next(answers)

                with mock.patch('builtins.input', respond), contextlib.redirect_stdout(io.StringIO()):
                    commands.do_setup(state)
                self.assertTrue(any(region_label + ' (optional)' in prompt for prompt in prompts))
                profile = state['profile']
                self.assertEqual((profile['country'], profile['region'], profile['place']), (country, region, 'other'))
                answers = iter(['', '', '', '', '', '-', '-', '-', ''])
                with mock.patch('builtins.input', respond), contextlib.redirect_stdout(io.StringIO()):
                    commands.do_setup(state)
                self.assertEqual(templates.where(state['profile']), '')

    def test_setup_asks_again_when_someone_says_they_live_everywhere(self):
        answers = iter(['Avery Exampleton', '', 'avery@example.com', '', '', '', '', '', 'everywhere', 'the moon', str(list(laws.PLACES).index('canada_other') + 1)])  # Canada, outside Quebec, wherever the US states put it
        shown = io.StringIO()
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(shown):
            commands.do_setup(self.state)
        self.assertEqual(self.state['profile']['place'], 'canada_other')
        self.assertEqual(self.state['profile']['name'], 'Avery Exampleton', 'nothing they typed was thrown away')
        self.assertIn('Pick one number from the list', shown.getvalue())
        # A missing name on a fresh profile keeps the other answers and asks again.
        self.state['profile'] = None
        answers = iter(['', '', 'avery@example.com', '', '', '', '', '', str(list(laws.PLACES).index('other') + 1), 'Avery Exampleton', '', '', '', '', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()):
            commands.do_setup(self.state)
        self.assertEqual((self.state['profile']['name'], self.state['profile']['place']), ('Avery Exampleton', 'other'))

    def test_other_names_go_in_the_letter_and_on_the_forms_page_each_on_its_own(self):
        # Brokers often file a person under a name without accents or a former name; the letter must carry each one.
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', 'Canada', 'quebec',
                           other_names=' Avery  Example , avery example, Ávery Exampleton-Smith')
        self.assertEqual(self.state['profile']['other_names'], 'Avery Example, Ávery Exampleton-Smith', 'tidied, and each name once')
        broker = {'name': 'Example Broker', 'email': 'privacy@broker.example.com'}
        subject, body = templates.first_letter(self.state['profile'], broker, 'quebec', 'req-1a2b3c4d')
        self.assertIn('I am Avery Exampleton, also known as Avery Example and Ávery Exampleton-Smith. This is my own request', body)
        self.assertIn('  Full legal name: Avery Exampleton\n  Other name: Avery Example\n  Other name: Ávery Exampleton-Smith\n  Email address:', body)
        self.assertIn('from Avery Exampleton [req-1a2b3c4d]', subject, 'the subject keeps the legal name only')
        self.assertTrue(templates.form_text(self.state['profile'], 'quebec', 'req-1a2b3c4d').endswith('Avery Exampleton, also known as Avery Example and Ávery Exampleton-Smith'))
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', 'Canada', 'quebec', other_names='A Example, B Example, C Example')
        self.assertTrue(templates.known_as(self.state['profile']).endswith('also known as A Example, B Example and C Example'))
        for wrong in ('avery exampleton', '123'):
            with self.assertRaises(errors.Oops):
                person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', 'Canada', 'quebec', other_names=wrong)
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', 'Canada', 'quebec')
        self.assertNotIn('other_names', self.state['profile'])
        self.assertNotIn('also known as', templates.first_letter(self.state['profile'], broker, 'quebec', 'req-1a2b3c4d')[1])

    def test_the_forms_page_gives_each_other_name_its_own_button(self):
        request = self.sent_request()
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', other_names='Avery Example')
        replies.read_reply(self.state, request['ref'], 'Please use our web form to submit your request.')
        page = Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('<button data-copy="Avery Exampleton">Copy name</button> <button data-copy="Avery Example">Copy other name: Avery Example</button>', page)

    def test_other_names_that_differ_only_by_case_count_once_and_other_spellings_stay(self):
        person.set_profile(self.state, 'Ava Weiß', 'ava@example.com', '', '', '', 'other', other_names='Ava Weiss, ava weiss, AVA WEISS, Ava Weiß-Example')
        self.assertEqual(self.state['profile']['other_names'], 'Ava Weiss, Ava Weiß-Example')
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Ava Weiß', 'ava@example.com', '', '', '', 'other', other_names='ava weiß')

    def test_setup_and_the_assistant_set_other_names(self):
        answers = iter(['Avery Exampleton', 'Avery Example', 'avery@example.com', '', '', '', '', '', '1'])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()):
            commands.do_setup(self.state)
        self.assertEqual(self.state['profile']['other_names'], 'Avery Example')
        answers = iter(['', '-', '', '', '', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()):
            commands.do_setup(self.state)
        self.assertNotIn('other_names', self.state['profile'], '- clears it')
        storage.save(self.state)
        out, failed = mcp_call('fdb_setup', name='Avery Exampleton', other_names='Avery Example', email='avery@example.com', place='quebec')
        self.assertFalse(failed)
        self.assertEqual(out['other_names'], 'Avery Example')
        self.assertIn('other_names', next(t for t in mcp_server.TOOLS if t[0] == 'fdb_setup')[2])

    def test_a_californian_is_told_about_the_states_own_service(self):
        answers = iter(['Avery Exampleton', '', 'avery@example.com', '', '', '', '', '', '1'])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_setup(self.state)
        self.assertIn('https://privacy.ca.gov/drop/', shown.getvalue())
        self.assertIn('every 45 days', shown.getvalue())
        answers = iter(['Avery Exampleton', '', 'avery@example.com', 'avery.other@example.com', 'n', '', '', '', '', '6'])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_setup(self.state)
        self.assertNotIn('DROP', shown.getvalue())
        self.assertEqual(self.state['profile']['email2'], 'avery.other@example.com')
        self.assertIn('both email addresses', shown.getvalue())
        storage.save(self.state)
        result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_setup', 'arguments': {'name': 'Avery Exampleton', 'email': 'avery@example.com', 'place': 'california'}}})['result']
        self.assertIn('privacy.ca.gov/drop', result['content'][0]['text'])

    def test_setup_says_where_letters_go_from_with_your_own_domain_and_several_addresses(self):
        answers = iter(['Avery Exampleton', '', 'avery@example.com', 'a@example.org, b@example.net', 'n', 'optout.example.net', '', '', '', '6'])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_setup(self.state)
        self.assertIn('Each broker is written from an address of its own at optout.example.net', shown.getvalue())
        self.assertIn('Letters give brokers avery@example.com, a@example.org, b@example.net to find you by.', shown.getvalue())
        self.assertNotIn('both email addresses', shown.getvalue())
        answers = iter(['', '', '', '', '', '-', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_setup(self.state)
        self.assertNotIn('alias_domain', self.state['profile'])
        self.assertIn('Letters will list all 3 email addresses', shown.getvalue())
