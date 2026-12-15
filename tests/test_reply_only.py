"""A mailbox made only for privacy requests: brokers reply to it, but it is never a detail to find someone by."""

import contextlib
import io
import json
from pathlib import Path
from unittest import mock

from fuck_data_brokers import commands, errors, mcp_server, pages, person, roster, storage, tracker

from .support import REGISTRY, FdbCase

NEW, KNOWN = 'avery.requests@example.org', 'avery@example.com'


class ReplyOnlyTests(FdbCase):
    def setup_reply_only(self, **where):
        details = {'city': 'Sampleville', 'region': 'CA', 'country': 'USA', 'place': 'california', **where}
        person.set_profile(self.state, 'Avery Exampleton', NEW, details['city'], details['region'], details['country'], details['place'], KNOWN, True)
        roster.import_registry(self.state, REGISTRY)

    def details_block(self, body):
        return body.split('locate my records:\n', 1)[1].split('\n\n', 1)[0]

    def test_letters_give_only_the_address_brokers_know_and_say_what_the_new_one_is(self):
        self.setup_reply_only()
        letter = tracker.prepare(self.state, 1)[0]
        block = self.details_block(letter['body'])
        self.assertIn('Email address: ' + KNOWN, block)
        self.assertNotIn(NEW, block, 'no broker can hold an address made for this, so it is not a detail to find anyone by')
        self.assertNotIn('Other email address', block)
        self.assertIn('I am writing from ' + NEW + ', an address I use only for privacy requests', letter['body'])
        self.assertIn('please do not add it to them or link it to me', letter['body'])
        self.assertIn(NEW, Path(letter['draft']).read_text(encoding='utf-8').split('\n\n', 1)[0], 'it is still sent from the new mailbox, so replies come back there')

    def test_without_it_letters_list_both_addresses_as_before(self):
        person.set_profile(self.state, 'Avery Exampleton', NEW, 'Sampleville', 'CA', 'USA', 'california', KNOWN)
        roster.import_registry(self.state, REGISTRY)
        body = tracker.prepare(self.state, 1)[0]['body']
        self.assertIn('Email address: ' + NEW, self.details_block(body))
        self.assertIn('Other email address: ' + KNOWN, self.details_block(body))
        self.assertNotIn('only for privacy requests', body)
        self.assertNotIn('reply_only', self.state['profile'])

    def test_it_needs_the_address_brokers_know(self):
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Avery Exampleton', NEW, '', '', '', 'california', '', True)
        for not_yes in ('n', 'yes', 1):  # only a real True turns it on
            person.set_profile(self.state, 'Avery Exampleton', NEW, '', '', '', 'california', KNOWN, not_yes)
            self.assertNotIn('reply_only', self.state['profile'], repr(not_yes))

    def test_forms_offer_only_the_address_brokers_know(self):
        self.setup_reply_only()
        self.state['brokers']['form-only'] = {'name': 'Form Only Broker Inc', 'email': '', 'website': 'https://formonly.example.com', 'rights_url': 'https://formonly.example.com/privacy'}
        tracker.prepare_forms(self.state, 10, 'form only')
        page = Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('data-copy="' + KNOWN + '">Copy email', page)
        self.assertNotIn(NEW, page)
        storage.save(self.state)
        call = lambda tool, **args: json.loads(mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']['content'][0]['text'])
        enter = call('fdb_forms', match='form only')['forms'][0]['enter']
        self.assertEqual(enter['email'], KNOWN)
        self.assertNotIn('email2', enter)
        self.assertNotIn(NEW, json.dumps(enter))

    def test_with_a_catch_all_domain_too_the_new_mailbox_is_never_given_and_each_address_stands_alone(self):
        other = 'avery.old@example.net'
        person.set_profile(self.state, 'Avery Exampleton', NEW, 'Sampleville', 'CA', 'USA', 'california', KNOWN + ', ' + other, True, 'optout.example.net')
        roster.import_registry(self.state, REGISTRY)
        letter = tracker.prepare(self.state, 1)[0]
        alias = person.for_broker(self.state['profile'], self.state['brokers'][letter['broker']])['email']
        self.assertNotIn(NEW, letter['body'], 'the mailbox made for these requests is never handed to a broker')
        self.assertEqual(self.details_block(letter['body']).count('@'), 2)
        self.assertIn('Email address: ' + KNOWN, letter['body'])
        self.assertIn('Other email address: ' + other, letter['body'])
        self.assertIn('I am writing from ' + alias, letter['body'])
        send = Path(pages.write_send_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('<b>From:</b> ' + alias, send, 'a mail link cannot choose the From address, so the card names it')
        self.state['brokers']['form-only'] = {'name': 'Form Only Broker Inc', 'email': '', 'website': 'https://formonly.example.com', 'rights_url': 'https://formonly.example.com/privacy'}
        tracker.prepare_forms(self.state, 10, 'form only')
        page = Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('data-copy="' + KNOWN + '">Copy email', page)
        self.assertIn('data-copy="' + other + '">Copy other email', page)
        self.assertNotIn('optout.example.net', page, 'no broker can find you by a per-broker address')
        self.assertNotIn(NEW, page)
        storage.save(self.state)
        call = lambda tool, **args: json.loads(mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']['content'][0]['text'])
        enter = call('fdb_forms', match='form only')['forms'][0]['enter']
        self.assertEqual((enter['email'], enter['email2']), (KNOWN, other), 'one address per value')

    def test_switching_it_on_rewrites_only_letters_not_sent_yet(self):
        person.set_profile(self.state, 'Avery Exampleton', NEW, 'Sampleville', 'CA', 'USA', 'california', KNOWN)
        roster.import_registry(self.state, REGISTRY)
        sent, waiting = tracker.prepare(self.state, 2)
        tracker.mark_sent(self.state, [sent['ref']])
        old_sent_body = sent['body']
        storage.save(self.state)
        call = lambda tool, **args: json.loads(mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']['content'][0]['text'])
        out = call('fdb_setup', name='Avery Exampleton', email=NEW, email2=KNOWN, city='Sampleville', region='CA', country='USA', place='california', reply_only='yes')
        self.assertTrue(out['reply_only'])
        self.assertEqual(out['rewritten'], [waiting['ref']])
        state = storage.load()
        self.assertNotIn(NEW, self.details_block(state['requests'][waiting['ref']]['body']))
        self.assertEqual(state['requests'][sent['ref']]['body'], old_sent_body, 'what went out stays as it went out')

    def test_a_no_kept_with_enter_when_setup_asks_again_stays_no(self):
        # The name is missing, so setup asks again; Enter keeps every earlier answer, the "n" included.
        answers = iter(['', '', NEW, KNOWN, 'n', '', '', '', '', '1', 'Avery Exampleton', '', '', '', '', '', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_setup(self.state)
        self.assertEqual(self.state['profile']['name'], 'Avery Exampleton')
        self.assertNotIn('reply_only', self.state['profile'])
        self.assertIn('both email addresses', shown.getvalue())
        # And a "y" kept the same way stays yes; setup run again later shows it as the default.
        self.state['profile'] = None
        answers = iter(['', '', NEW, KNOWN, 'y', '', '', '', '', '1', 'Avery Exampleton', '', '', '', '', '', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_setup(self.state)
        self.assertTrue(self.state['profile']['reply_only'])
        self.assertIn('Letters give brokers only ' + KNOWN, shown.getvalue())
        asked = []
        answers = iter([''] * 10)
        with mock.patch('builtins.input', lambda prompt='': asked.append(prompt) or next(answers)), contextlib.redirect_stdout(io.StringIO()):
            commands.do_setup(self.state)
        self.assertTrue(any('(y/n) [y]' in prompt for prompt in asked))
        self.assertTrue(self.state['profile']['reply_only'])

    def test_setup_asks_about_it_only_when_there_is_a_second_address_and_insists_on_y_or_n(self):
        asked = []
        answers = iter(['Avery Exampleton', '', NEW, '', '', '', '', '', '1'])
        with mock.patch('builtins.input', lambda prompt='': asked.append(prompt) or next(answers)), contextlib.redirect_stdout(io.StringIO()):
            commands.do_setup(self.state)
        self.assertFalse(any('(y/n)' in prompt for prompt in asked))
        self.assertNotIn('reply_only', self.state['profile'])
        answers = iter(['', '', '', KNOWN, 'maybe', 'yes', '', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()) as shown:
            commands.do_setup(self.state)
        self.assertIn('Answer y or n.', shown.getvalue())
        self.assertTrue(self.state['profile']['reply_only'])
        # /back from the field after it skips over it when there is no second address.
        answers = iter(['', '', '', '-', '/back', '/back', '', '', '', '', '', '', ''])
        with mock.patch('builtins.input', lambda prompt='': next(answers)), contextlib.redirect_stdout(io.StringIO()):
            commands.do_setup(self.state)
        self.assertNotIn('reply_only', self.state['profile'])
        self.assertNotIn('email2', self.state['profile'])

