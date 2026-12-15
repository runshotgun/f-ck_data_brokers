"""Plus addressing: letters go from you+word@, each broker is asked to reply to you+broker@, and the inbox reads that
address to know which request a reply is about. Made-up names and addresses only."""

import contextlib
import email
import email.policy
import io
import os
import time
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, errors, gmail, inbound, mailapi, mailsettings, mcp_server, pages, person, storage, tracker

from . import test_inbox
from .support import FdbCase


class PlusTagTests(FdbCase):
    raw_mail, imap_server = test_inbox.InboxTests.raw_mail, test_inbox.InboxTests.imap_server  # the same stand-in mailbox, without its tests

    def tagged_request(self):
        request = self.sent_request()
        self.state['profile']['plus_tag'] = 'privacy'
        broker = self.state['brokers'][request['broker']]
        return request, broker, 'avery+' + person.broker_words(broker) + '@example.com'

    @staticmethod
    def signed(domain, how='dkim=pass header.i=@'):
        """The line a mail provider writes at the top of a mail it took in, here saying the broker's domain signed it."""
        return {'Authentication-Results': 'mx.example.com; ' + how + domain + '; spf=pass smtp.mailfrom=' + domain}

    def read(self, request, box):
        Mailbox, calls = self.imap_server({request['ref']: box})
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            return inbound.inbox(self.state, 'app-password-for-test', Mailbox), calls

    def test_the_profile_takes_one_plain_word_and_never_with_a_catch_all_domain(self):
        base = ('Avery Exampleton', 'avery@example.com', '', '', '', 'california')
        self.assertEqual(person.set_profile(self.state, *base, plus_tag=' +Privacy ')['plus_tag'], 'privacy')
        for args, kwargs in ((base, {'plus_tag': 'two words'}), (base, {'plus_tag': 'privacy', 'alias_domain': 'optout.example.net'}),
                             (('Avery Exampleton', 'avery+old@example.com', '', '', '', 'california'), {'plus_tag': 'privacy'})):
            with self.subTest(args=args, kwargs=kwargs), self.assertRaises(errors.Oops):
                person.set_profile(self.state, *args, **kwargs)

    def test_a_letter_goes_from_the_plus_word_and_asks_for_replies_at_the_brokers_own_address(self):
        self.person()
        person.set_profile(self.state, **{**{k: self.state['profile'].get(k, '') for k in ('name', 'email', 'city', 'region', 'country', 'place')}, 'plus_tag': 'privacy'})
        request = tracker.prepare(self.state, 1)[0]
        reply_to = 'avery+' + person.broker_words(self.state['brokers'][request['broker']]) + '@example.com'
        draft = email.message_from_bytes(Path(request['draft']).read_bytes(), policy=email.policy.default)
        self.assertEqual((draft['From'], draft['Reply-To']), ('avery+privacy@example.com', reply_to))
        self.assertIn('Please reply to ' + reply_to, request['body'])
        self.assertIn('avery@example.com', request['body'], 'the address brokers know still finds the person')
        self.assertIn('avery+privacy@example.com', Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'), 'the send page names the From')
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.com', 'FDB_SMTP_PASS': 'app-password-for-test'}):
            self.assertEqual(len(tracker.send_all(self.state)), 1)
        sent = seen['messages'][0]
        self.assertEqual((sent['From'], sent['Reply-To'], sent['Bcc']), ('avery+privacy@example.com', reply_to, 'avery@example.com'))

    def test_setup_plus_changes_only_the_plus_word_and_the_assistant_keeps_it(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', other_names='Avery Example')
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['setup', '--plus', 'privacy']), 0)
        profile = storage.load()['profile']
        self.assertEqual((profile['plus_tag'], profile['other_names'], profile['city']), ('privacy', 'Avery Example', 'Sampleville'))
        self.assertIn('avery+privacy@example.com', shown.getvalue())
        reply = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_setup', 'arguments': {
            'name': 'Avery Exampleton', 'email': 'avery@example.com', 'place': 'california'}}})['result']
        self.assertFalse(reply['isError'], reply)
        self.assertEqual(storage.load()['profile']['plus_tag'], 'privacy', 'left out by the assistant: kept as the person set it')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['setup', '--plus', '-']), 0)
        self.assertNotIn('plus_tag', storage.load()['profile'])

    def test_a_reply_to_the_brokers_plus_address_from_its_own_domain_needs_no_reference(self):
        request, broker, tag = self.tagged_request()
        domain = broker['email'].split('@')[1]
        found, _ = self.read(request, {b'1': self.raw_mail('privacy@' + domain, 'Your data', 'We found no records matching your details.', '<r1@x>', headers={'To': tag, **self.signed(domain)})})
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(request['ref'], 'no_record')])
        self.assertEqual(request['state'], 'no_record')

    def test_the_same_reply_to_the_plain_address_keeps_the_upstream_rule(self):
        request, broker, _ = self.tagged_request()
        domain = broker['email'].split('@')[1]
        found, _ = self.read(request, {b'1': self.raw_mail('privacy@' + domain, 'Your data', 'We found no records matching your details.', '<r1@x>', headers={'To': 'avery@example.com'})})
        self.assertEqual([item['kind'] for item in found], ['unconfirmed'], 'no reference, no tag: listed, nothing changed')
        self.assertEqual(request['state'], 'sent')

    def test_a_reply_to_the_brokers_plus_address_from_another_domain_is_listed_with_the_broker_named(self):
        # The word is easy to guess, so mail from anyone else changes nothing; the person reads it.
        request, broker, tag = self.tagged_request()
        found, _ = self.read(request, {b'1': self.raw_mail('agent@contractor.example', 'Your data', 'We have deleted it.', '<r1@x>', headers={'Delivered-To': tag})})
        self.assertEqual([(item['ref'], item['kind'], item['broker']) for item in found], [(request['ref'], 'stranger', broker['name'])])
        self.assertEqual(request['state'], 'sent')

    def test_mail_to_the_sending_address_from_the_brokers_domain_names_its_only_open_request(self):
        request, broker, _ = self.tagged_request()
        domain = broker['email'].split('@')[1]
        found, _ = self.read(request, {b'1': self.raw_mail('support@' + domain, 'Ticket 4471', 'We have deleted your information.', '<r1@x>', headers={'To': 'Avery <avery+privacy@example.com>', **self.signed(domain)})})
        self.assertEqual([item['kind'] for item in found], ['done'])

    def test_your_own_copy_from_a_plus_address_is_yours(self):
        request, _, tag = self.tagged_request()
        found, calls = self.read(request, {b'1': self.raw_mail('avery+privacy@example.com', request['subject'], 'Please delete my data.', '<own@x>', headers={'Reply-To': tag})})
        self.assertEqual(found, [])
        self.assertNotIn(('fetch', '(BODY.PEEK[])'), calls, 'never downloaded')

    def test_gmail_and_graph_give_the_recipients(self):
        request, broker, tag = self.tagged_request()
        domain = broker['email'].split('@')[1]
        raw = ('Authentication-Results: ' + self.signed(domain)['Authentication-Results'] + '\r\nFrom: privacy@' + domain + '\r\nTo: ' + tag + '\r\nSubject: Your data\r\nMessage-ID: <reply>\r\n\r\nWe have deleted your record.').encode()
        mailsettings.save({'transport': 'gmail', 'client_id': 'desktop', 'email': 'avery@example.com'})
        after = request['sent_at'] + 3600  # it came after the letter: nothing that came first answers it
        head = {'internalDate': str(int(after * 1000)), 'payload': {'headers': [
            {'name': 'From', 'value': 'privacy@' + domain}, {'name': 'Subject', 'value': 'Your data'}, {'name': 'Message-ID', 'value': '<reply>'},
            {'name': 'Delivered-To', 'value': tag}]}}
        with mock.patch.dict(os.environ, {'FDB_GMAIL_ACCESS_TOKEN': 'fake'}), \
                mock.patch.object(mailapi, 'request', side_effect=[{'emailAddress': 'avery@example.com'}, {'messages': [{'id': 'one'}]}, head, {'raw': gmail.encoded(raw)}]) as api:
            self.assertEqual([r['kind'] for r in inbound.inbox(self.state)], ['done'])
        self.assertIn('metadataHeaders=Delivered-To', api.call_args_list[2].args[1])
        request['state'] = 'sent'
        self.state['read'] = []
        mailsettings.save({'transport': 'graph', 'tenant': 'common', 'client_id': 'desktop', 'email': 'avery@example.com'})
        meta = {'from': {'emailAddress': {'address': 'privacy@' + domain}}, 'subject': 'Your data', 'id': '1', 'internetMessageId': '<reply2>',
                'receivedDateTime': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(after)), 'internetMessageHeaders': [{'name': 'To', 'value': tag}]}
        with mock.patch.dict(os.environ, {'FDB_GRAPH_ACCESS_TOKEN': 'fake'}), \
                mock.patch.object(mailapi, 'request', side_effect=[{'mail': 'avery@example.com'}, {'value': [meta]}, raw.replace(b'<reply>', b'<reply2>')]):
            self.assertEqual([r['kind'] for r in inbound.inbox(self.state)], ['done'])
        self.assertEqual(request['state'], 'done')

    def test_a_tag_match_needs_the_brokers_signature_not_only_its_from_line(self):
        request, broker, tag = self.tagged_request()
        domain = broker['email'].split('@')[1]
        forged = {'Authentication-Results': 'mx.example.com; spf=pass smtp.mailfrom=elsewhere.example; dmarc=none header.from=' + domain}
        found, _ = self.read(request, {b'1': self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r1@x>', headers={'To': tag, **forged})})
        self.assertEqual([item['kind'] for item in found], ['unconfirmed'])
        self.assertEqual(request['state'], 'sent')
        self.state['read'] = []
        found, _ = self.read(request, {b'2': self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r2@x>', headers={'To': tag, **self.signed(domain, 'dmarc=pass (p=NONE) header.from=')})})
        self.assertEqual([item['kind'] for item in found], ['done'], 'DMARC aligned with the From domain is enough')

    def test_plus_addresses_count_only_with_a_plus_word_and_only_as_mailboxes(self):
        request, broker, tag = self.tagged_request()
        domain = broker['email'].split('@')[1]
        for name, to, word in (('no plus word set: an alias used before for an account', tag, None),
                               ('the address is only in the display name', '"' + tag + '" <avery@example.com>', 'privacy')):
            with self.subTest(name):
                self.state['read'], request['state'] = [], 'sent'
                self.state['profile'].pop('plus_tag', None)
                self.state['profile'].update({'plus_tag': word} if word else {})
                found, _ = self.read(request, {b'1': self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r1@x>', headers={'To': to, **self.signed(domain)})})
                self.assertEqual([item['kind'] for item in found], ['unconfirmed'], 'the upstream domain rule')
                self.assertEqual(request['state'], 'sent')

    def test_a_later_request_to_the_same_broker_takes_the_tag_match(self):
        request, broker, tag = self.tagged_request()
        domain = broker['email'].split('@')[1]
        old = dict(request, ref='req-0000aaaa', state='done')  # the one answered 180 days ago, asked again since
        self.state['requests'][old['ref']] = old
        found, _ = self.read(request, {b'1': self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r1@x>', headers={'To': tag, **self.signed(domain)})})
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(request['ref'], 'done')])

    def test_a_plus_word_that_is_also_a_broker_name_still_finds_the_other_brokers_reply(self):
        self.person()
        first, second = tracker.prepare(self.state, 2)
        tracker.mark_sent(self.state, [first['ref'], second['ref']])
        words = person.broker_words(self.state['brokers'][first['broker']])
        domain = self.state['brokers'][second['broker']]['email'].split('@')[1]
        self.assertNotEqual(domain, self.state['brokers'][first['broker']]['email'].split('@')[1])
        self.state['profile']['plus_tag'] = words
        found, _ = self.read(first, {b'1': self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r1@x>', headers={'To': 'avery+' + words + '@example.com', **self.signed(domain)})})
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(second['ref'], 'done')])

    def test_your_own_configured_plus_address_stays_yours(self):
        self.assertTrue(inbound.yours({'email': 'avery@example.net'}, {'avery+old@example.com'}, 'avery+old@example.com'))

    def test_a_new_plus_word_rewrites_the_draft_from_line(self):
        self.person()
        self.state['profile']['plus_tag'] = 'privacy'
        request = tracker.prepare(self.state, 1)[0]
        self.state['profile']['plus_tag'] = 'removal'
        self.assertEqual(tracker.redraft(self.state), [request['ref']])
        draft = email.message_from_bytes(Path(request['draft']).read_bytes(), policy=email.policy.default)
        self.assertEqual(draft['From'], 'avery+removal@example.com')
        self.assertEqual(tracker.redraft(self.state), [], 'written once')

    def test_a_plus_word_is_refused_while_simplelogin_sends(self):
        self.person()
        self.state['simplelogin'] = {'mailbox': 'avery@example.com', 'choice': 'auto'}
        with self.assertRaises(errors.Oops):
            person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'california', plus_tag='privacy')

    def test_the_send_page_gives_the_reply_address(self):
        self.person()
        self.state['profile']['plus_tag'] = 'privacy'
        request = tracker.prepare(self.state, 1)[0]
        reply_to = 'avery+' + person.broker_words(self.state['brokers'][request['broker']]) + '@example.com'
        self.assertIn('Reply-To:</b> ' + reply_to, Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'))

    def test_only_your_providers_own_verdict_counts_over_imap(self):
        request, broker, tag = self.tagged_request()
        domain = broker['email'].split('@')[1]
        planted = {'Authentication-Results': 'mx.elsewhere.example; dkim=pass header.i=@' + domain}
        found, _ = self.read(request, {b'1': self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r1@x>', headers={'To': tag, **planted})})
        self.assertEqual([item['kind'] for item in found], ['unconfirmed'], 'a line the sender wrote, left on top by a server that writes none')
        self.state['read'] = []
        found, _ = self.read(request, {b'2': self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r2@x>', headers={'To': tag, **self.signed(domain, 'dkim=pass header.i=privacy@')})})
        self.assertEqual([item['kind'] for item in found], ['done'], 'a full DKIM identity names its domain after the @')

    def test_a_reply_that_came_before_the_later_request_does_not_answer_it(self):
        request, broker, tag = self.tagged_request()
        domain = broker['email'].split('@')[1]
        old = dict(request, ref='req-0000aaaa', state='done', sent_at=request['sent_at'] - 200 * 86400)
        self.state['requests'][old['ref']] = old
        early = self.raw_mail('privacy@' + domain, 'Your data', 'We have deleted your record.', '<r1@x>', headers={'To': tag, **self.signed(domain)})
        real = test_inbox.imap_heads  # the server's arrival time for it: 90 days before the later letter
        with mock.patch.object(test_inbox, 'imap_heads', lambda box, numbers: real(box, numbers, {b'1': request['sent_at'] - 90 * 86400})):
            found, _ = self.read(request, {b'1': early})
        self.assertNotIn((request['ref'], 'done'), [(item['ref'], item['kind']) for item in found])
        self.assertEqual(request['state'], 'sent')

    def test_recipients_are_read_as_an_address_list(self):
        self.assertEqual(inbound.plus_words({'avery@example.com'}, 'Avery (old (avery+spokeo@example.com) alias) <avery@example.com>, avery+acme@example.com'), {'acme'})

    def test_graph_sends_from_the_mailbox_and_keeps_the_reply_address(self):
        from fuck_data_brokers import cloudmail, outbound
        graph = cloudmail.Graph.__new__(cloudmail.Graph)
        graph.headers, graph.address = {}, 'avery@example.com'
        message = outbound.make_email({'email': 'avery+acme@example.com', 'sender': 'avery+privacy@example.com'}, 'privacy@acme.example', 'Request', 'Text')
        with mock.patch.object(mailapi, 'request') as api:
            graph.send(message)
        sent = email.message_from_bytes(__import__('base64').b64decode(api.call_args.args[3]), policy=email.policy.default)
        self.assertEqual((sent['From'], sent['Reply-To']), ('avery@example.com', 'avery+acme@example.com'))

    def test_a_new_plus_word_rewrites_a_queued_reminder_draft(self):
        from fuck_data_brokers import records
        self.person()
        self.state['profile']['plus_tag'] = 'privacy'
        request = tracker.prepare(self.state, 1)[0]
        broker = self.state['brokers'][request['broker']]
        path = records.queue(self.state, self.state['profile'], broker, request['ref'], 'reminder', 'Reminder', 'Text')
        self.state['profile']['plus_tag'] = 'removal'
        tracker.redraft(self.state)
        self.assertEqual(email.message_from_bytes(Path(path).read_bytes(), policy=email.policy.default)['From'], 'avery+removal@example.com')
