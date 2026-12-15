"""Exercise mail APIs with simulated responses only."""

import base64
import concurrent.futures
import contextlib
import email
import email.policy
import hashlib
import http.client
import io
import json
import os
import queue
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

from fuck_data_brokers import cli, cloudmail, errors, gmail, inbound, mailapi, mailsettings, mcp_server, prompts, records, storage, tracker, vault

from .support import FdbCase


class GmailTests(FdbCase):
    def test_incomplete_metadata_stops_without_printing_provider_data(self):
        for provider, responses in (
            (gmail.Gmail, [{'messages': [{'id': 'one'}]}, {'payload': {'headers': []}, 'internalDate': 'private-value'}]),
            (gmail.Gmail, [{'messages': [{'id': '..'}]}]),
            (cloudmail.Graph, [{'value': [{'id': 'one', 'receivedDateTime': 'private-value'}]}]),
            (cloudmail.Graph, [{'value': [{'id': 'one', 'receivedDateTime': '2026-12-14T12:30:00Z', 'from': 'private-value'}]}]),
        ):
            with mock.patch.object(mailapi, 'request', side_effect=[{}] + responses), self.assertRaises(errors.Oops) as caught:
                list(provider('token').messages(0))
            self.assertNotIn('private-value', str(caught.exception))

    @mock.patch('socket.getfqdn', side_effect=AssertionError('Loopback sign-in must not wait for DNS'))
    def test_callback_only_accepts_the_original_state_and_binds_the_code_to_the_verifier(self, lookup):
        links = queue.Queue()
        with mock.patch('builtins.print', side_effect=links.put), concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(gmail.authorization, 'client', True)
            url = urlsplit(links.get(timeout=5).splitlines()[-1])
            args = parse_qs(url.query)
            redirect = urlsplit(args['redirect_uri'][0])
            for state, status in [('wrong', 400), (args['state'][0], 200)]:
                connection = http.client.HTTPConnection('127.0.0.1', redirect.port, timeout=5)
                connection.request('GET', '/?code=sample&state=' + state)
                result = connection.getresponse()
                result.read()
                self.assertEqual(result.status, status)
                connection.close()
            answer = pending.result(timeout=5)
        self.assertEqual(answer['code'], 'sample')
        lookup.assert_not_called()
        self.assertEqual(redirect.hostname, '127.0.0.1')
        self.assertEqual(args['code_challenge'], [gmail.encoded(hashlib.sha256(answer['code_verifier'].encode()).digest())])
        self.assertEqual(args['access_type'], ['offline'])
        self.assertNotIn('modify', args['scope'][0])

    def test_gmail_uses_the_api_for_sending_and_only_reads_matched_mail(self):
        self.person()
        mailsettings.save({'transport': 'gmail', 'client_id': 'desktop', 'email': 'avery@example.com'})
        letter = tracker.prepare(self.state, 1)[0]
        profile = {'emailAddress': 'avery@example.com'}
        with mock.patch.dict(os.environ, {'FDB_GMAIL_ACCESS_TOKEN': 'fake'}), mock.patch.object(mailapi, 'request', side_effect=[profile, {'id': 'sent'}]) as api:
            self.assertEqual(tracker.send_all(self.state), [letter['ref']])
            route = api.call_args.args
            self.assertTrue(route[1].endswith('/messages/send'))
            self.assertIn(letter['ref'].encode(), base64.urlsafe_b64decode(json.loads(route[3])['raw'] + '==='))
        sender = self.state['brokers'][letter['broker']]['email']
        raw = ('From: %s\r\nSubject: Re: %s\r\nMessage-ID: <reply>\r\n\r\nWe have deleted your record.' % (sender, letter['ref'])).encode()

        def head(address, subject):
            return {'internalDate': '1780000000000', 'payload': {'headers': [
                {'name': 'From', 'value': address}, {'name': 'Subject', 'value': subject}, {'name': 'Message-ID', 'value': '<reply>'}]}}

        results = [profile, {'messages': [{'id': 'one'}], 'nextPageToken': 'abc'}, head('other@example.org', 'unrelated'),
                   {'messages': [{'id': 'two'}]}, head(sender, letter['ref']), {'raw': gmail.encoded(raw)}]
        with mock.patch.dict(os.environ, {'FDB_GMAIL_ACCESS_TOKEN': 'fake'}), mock.patch.object(mailapi, 'request', side_effect=results) as api:
            self.assertEqual([r['kind'] for r in inbound.inbox(self.state)], ['done'])
        self.assertIn('pageToken=abc', api.call_args_list[3].args[1])
        self.assertEqual([call.args[1] for call in api.call_args_list if 'format=raw' in call.args[1]], ['/gmail/v1/users/me/messages/two?format=raw'])
        self.assertTrue(all(len(call.args) == 3 for call in api.call_args_list))

    def test_client_secret_and_refresh_are_only_sent_to_google(self):
        with mock.patch.dict(os.environ, {'FDB_GMAIL_CLIENT_SECRET': 'fake'}), mock.patch.object(mailapi, 'request', return_value={}) as api:
            gmail.google({'client_id': 'test'}, 'refresh')
        host, path, _, body = api.call_args.args
        self.assertEqual((host, path), ('oauth2.googleapis.com', '/token'))
        self.assertIn(b'grant_type=refresh_token', body)
        self.assertIn(b'client_secret=fake', body)


class GraphTests(FdbCase):
    def setUp(self):
        super().setUp()
        self.person()
        self.settings = {'transport': 'graph', 'tenant': 'common', 'client_id': 'fake-app', 'email': 'avery@example.com'}
        mailsettings.save(self.settings)
        env = mock.patch.dict(os.environ, {'FDB_GRAPH_ACCESS_TOKEN': 'test-token'})
        env.start()
        self.addCleanup(env.stop)

    def test_device_flow_handles_pending_and_slow_down_and_does_not_save_tokens(self):
        storage.save(self.state)
        pending = mailapi.Rejected('login', 400, b'{"error":"authorization_pending"}')
        slow = mailapi.Rejected('login', 400, b'{"error":"slow_down"}')
        grant = {'device_code': 'device-value', 'user_code': 'FAKE-CODE', 'interval': 2, 'expires_in': 60}
        results = [grant, pending, slow, {'access_token': 'temp-value', 'refresh_token': 'renew-value'}, {'mail': 'avery@example.com'}]
        with mock.patch.object(mailapi, 'request', side_effect=results) as api, mock.patch.object(cloudmail.time, 'sleep') as wait, \
                mock.patch.object(prompts, 'ask', side_effect=['fake-app', 'common']), mock.patch.object(vault, 'access') as keychain, \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['setup', '--mail', 'graph', '--remember']), 0)
        self.assertIn('FAKE-CODE', shown.getvalue())
        self.assertEqual(wait.call_args_list, [mock.call(2), mock.call(2), mock.call(7)])
        self.assertIn(b'offline_access', api.call_args_list[0].args[3])
        self.assertIn(b'device_code=device-value', api.call_args_list[1].args[3])
        settings = mailsettings.load()
        keychain.assert_called_once_with(settings, 'save', 'renew-value')
        for value in ('temp-value', 'device-value', 'renew-value'):
            self.assertNotIn(value, shown.getvalue() + json.dumps(storage.load()) + Path(self.folder.name, 'mail.json').read_text())

    def test_mailbox_check_precedes_send_and_refresh_rotation(self):
        tracker.prepare(self.state, 1)
        with mock.patch.object(mailapi, 'request', return_value={'mail': 'other@example.com'}) as api, self.assertRaises(errors.Oops):
            tracker.send_all(self.state)
        self.assertEqual(api.call_count, 1)
        self.assertEqual(len(records.unsent(self.state)), 1)
        settings = dict(self.settings, remember=True)
        with mock.patch.dict(os.environ, {'FDB_GRAPH_ACCESS_TOKEN': ''}), mock.patch.object(vault, 'access', return_value='old') as keychain, \
                mock.patch.object(mailapi, 'request', side_effect=[{'refresh_token': 'new', 'access_token': 'short'}, {'mail': 'avery@example.com'}]):
            cloudmail.connect(settings)
        keychain.assert_called_with(settings, 'save', 'new')

    def test_each_accepted_message_is_saved_and_a_refusal_never_kills_the_address(self):
        letters = tracker.prepare(self.state, 2)
        responses = [{'mail': 'avery@example.com'}, b'', mailapi.Rejected('graph', 429, b'')]
        with mock.patch.object(mailapi, 'request', side_effect=responses) as api, mock.patch('time.sleep'), \
                mock.patch('smtplib.SMTP', side_effect=AssertionError), self.assertRaises(errors.Oops):
            tracker.send_all(self.state)
        sent = api.call_args_list[1]
        self.assertEqual(sent.args[1], '/v1.0/me/sendMail')
        self.assertEqual(sent.kwargs['expect'], (202,))
        message = email.message_from_bytes(base64.b64decode(sent.args[3]), policy=email.policy.default)
        self.assertIn(letters[0]['ref'], message['Subject'])
        self.assertEqual(message['To'], self.state['brokers'][letters[0]['broker']]['email'])
        self.assertEqual(storage.load()['requests'][letters[0]['ref']]['sent_ids'], [message['Message-ID']])
        self.assertEqual([item['ref'] for item in records.unsent(self.state)], [letters[1]['ref']])

    def test_gmail_finds_a_reply_in_the_thread_of_a_letter_by_its_headers(self):
        letter = self.sent_request()
        letter['sent_ids'] = ['<letter-one@example.com>']
        mailsettings.save({'transport': 'gmail', 'client_id': 'desktop', 'email': 'avery@example.com'})
        raw = (b'From: agent@contractor.example\r\nSubject: Your data\r\nMessage-ID: <reply>\r\nIn-Reply-To: <letter-one@example.com>\r\n\r\n'
               b'We have deleted your record.')
        head = {'internalDate': '1780000000000', 'payload': {'headers': [
            {'name': 'From', 'value': 'agent@contractor.example'}, {'name': 'Subject', 'value': 'Your data'}, {'name': 'Message-ID', 'value': '<reply>'},
            {'name': 'In-Reply-To', 'value': '<letter-one@example.com>'}]}}
        results = [{'emailAddress': 'avery@example.com'}, {'messages': [{'id': 'one'}]}, head, {'raw': gmail.encoded(raw)}]
        with mock.patch.dict(os.environ, {'FDB_GMAIL_ACCESS_TOKEN': 'fake'}), mock.patch.object(mailapi, 'request', side_effect=results) as api:
            self.assertEqual([r['kind'] for r in inbound.inbox(self.state)], ['done'])
        self.assertIn('metadataHeaders=In-Reply-To', api.call_args_list[2].args[1])
        self.assertEqual(letter['state'], 'done')

    def test_gmail_reads_every_copy_of_a_thread_header(self):
        first, second = self.sent_request(), self.sent_request()
        first['sent_ids'], second['sent_ids'] = ['<letter-a@example.com>'], ['<letter-b@example.com>']
        mailsettings.save({'transport': 'gmail', 'client_id': 'desktop', 'email': 'avery@example.com'})
        head = {'internalDate': '1780000000000', 'payload': {'headers': [
            {'name': 'From', 'value': 'agent@contractor.example'}, {'name': 'Subject', 'value': 'Your data'}, {'name': 'Message-ID', 'value': '<reply>'},
            {'name': 'References', 'value': '<letter-a@example.com>'}, {'name': 'References', 'value': '<letter-b@example.com>'}]}}
        with mock.patch.dict(os.environ, {'FDB_GMAIL_ACCESS_TOKEN': 'fake'}), \
                mock.patch.object(mailapi, 'request', side_effect=[{'emailAddress': 'avery@example.com'}, {'messages': [{'id': 'one'}]}, head]):
            self.assertEqual(inbound.inbox(self.state), [], 'a thread that names two requests is downloaded for neither')
        self.assertEqual((first['state'], second['state']), ('sent', 'sent'))

    def test_graph_finds_a_reply_in_the_thread_of_a_letter_by_its_headers(self):
        letter = self.sent_request()
        letter['sent_ids'] = ['<letter-one@example.com>']
        meta = {'from': {'emailAddress': {'address': 'agent@contractor.example'}}, 'subject': 'Your data', 'id': '1', 'internetMessageId': '<reply>',
                'receivedDateTime': '2026-12-14T03:21:00Z', 'internetMessageHeaders': [{'name': 'In-Reply-To', 'value': '<letter-one@example.com>'}]}
        raw = b'From: agent@contractor.example\r\nSubject: Your data\r\nMessage-ID: <reply>\r\nIn-Reply-To: <letter-one@example.com>\r\n\r\nWe have deleted your record.'
        with mock.patch.object(mailapi, 'request', side_effect=[{'mail': 'avery@example.com'}, {'value': [meta]}, raw]) as api:
            self.assertEqual([r['kind'] for r in inbound.inbox(self.state)], ['done'])
        self.assertIn('internetMessageHeaders', unquote(api.call_args_list[1].args[1]))
        self.assertEqual(letter['state'], 'done')

    def test_a_message_too_big_to_download_is_listed_once_and_the_rest_are_read(self):
        """Review R10.3: a reply over the download limit stopped every run at the same message. It is listed once from
        its header lines, marked as read, and the mail after it is still read."""
        letter = self.sent_request()
        letter['sent_ids'] = ['<letter-one@example.com>']
        meta = [{'from': {'emailAddress': {'address': 'agent@contractor.example'}}, 'subject': 'Your data ' + n, 'id': n, 'internetMessageId': '<' + n + '>',
                 'receivedDateTime': '2026-12-14T03:21:00Z', 'internetMessageHeaders': [{'name': 'In-Reply-To', 'value': '<letter-one@example.com>'}]} for n in ('big', 'small')]
        raw = b'From: agent@contractor.example\r\nSubject: Your data small\r\nMessage-ID: <small>\r\nIn-Reply-To: <letter-one@example.com>\r\n\r\nWe have deleted your record.'
        with mock.patch.object(mailapi, 'request', side_effect=[{'mail': 'avery@example.com'}, {'value': meta}, mailapi.TooLarge('Response from graph was too large.'), raw]):
            found = inbound.inbox(self.state)
        self.assertEqual([(r['ref'], r['kind']) for r in found], [(letter['ref'], 'unreadable'), (letter['ref'], 'done')])
        self.assertIn('too large', found[0]['meaning'])
        with mock.patch.object(mailapi, 'request', side_effect=[{'mail': 'avery@example.com'}, {'value': meta}]):
            self.assertEqual(inbound.inbox(self.state), [], 'neither is downloaded again')

    def test_graph_reads_a_page_whose_header_lines_pass_one_mebibyte(self):
        # All header lines of 25 mails (Received, DKIM, ARC) often pass 1 MiB. The real bounded reader runs here, with
        # only the connection simulated, so its size limit is the one a live run meets.
        letter = self.sent_request()
        letter['sent_ids'] = ['<letter-one@example.com>']
        filler = [{'name': 'ARC-Seal', 'value': 'x' * 45000}]
        meta = [{'from': {'emailAddress': {'address': 'news@shop.example'}}, 'subject': 'Sale ' + str(n), 'id': str(n), 'internetMessageId': '<n' + str(n) + '>',
                 'receivedDateTime': '2026-12-14T03:21:00Z', 'internetMessageHeaders': filler} for n in range(24)]
        meta.append({'from': {'emailAddress': {'address': 'agent@contractor.example'}}, 'subject': 'Your data', 'id': 'r', 'internetMessageId': '<reply>',
                     'receivedDateTime': '2026-12-14T03:21:00Z', 'internetMessageHeaders': filler + [{'name': 'In-Reply-To', 'value': '<letter-one@example.com>'}]})
        page = json.dumps({'value': meta}).encode()
        self.assertGreater(len(page), 1024 * 1024)
        raw = b'From: agent@contractor.example\r\nSubject: Your data\r\nMessage-ID: <reply>\r\nIn-Reply-To: <letter-one@example.com>\r\n\r\nWe have deleted your record.'

        class Connection:
            def __init__(self, host, **_):
                self.path = ''

            def request(self, method, path, body, headers):
                self.path = path
                asked.append(path)

            def getresponse(self):
                data = json.dumps({'mail': 'avery@example.com'}).encode() if self.path.startswith('/v1.0/me?') else raw if self.path.endswith('/$value') else page
                return mock.Mock(status=200, read=lambda n: data[:n])

            def close(self):
                pass

        asked = []
        with mock.patch.object(http.client, 'HTTPSConnection', Connection):
            self.assertEqual([r['kind'] for r in inbound.inbox(self.state)], ['done'])
        self.assertEqual(letter['state'], 'done')
        self.assertEqual(parse_qs(urlsplit(asked[1]).query)['$top'], ['25'], 'a page asks for 25 mails')

    def test_inbox_paginates_and_fetches_only_candidates_with_sender_checks(self):
        letter = self.sent_request()
        ref = letter['ref']
        sender = self.state['brokers'][letter['broker']]['email']

        def meta(number, who, subject):
            return {'from': {'emailAddress': {'address': who}}, 'subject': subject, 'id': str(number), 'internetMessageId': '<m%d>' % number,
                    'receivedDateTime': '2026-12-14T03:21:00.158Z'}

        def raw(number, who):
            return ('From: %s\r\nMessage-ID: <m%d>\r\nSubject: Re: %s\r\n\r\nYour data has been deleted.' % (who, number, ref)).encode()

        stranger = 'stranger@example.org'
        link = 'https://graph.microsoft.com' + cloudmail.Graph.inbox + '?$skip=2'
        first = {'value': [meta(1, stranger, 'Other mail'), meta(2, stranger, ref)], '@odata.nextLink': link}
        second = {'value': [meta(3, sender, ref)]}
        with mock.patch.object(mailapi, 'request', side_effect=[{'mail': 'avery@example.com'}, first, raw(2, stranger), second, raw(3, sender)]) as api:
            results = inbound.inbox(self.state)
        self.assertEqual([r['kind'] for r in results], ['stranger', 'done'])
        self.assertEqual(letter['state'], 'done')
        self.assertEqual([call.args[1] for call in api.call_args_list if '$value' in call.args[1]], ['/v1.0/me/messages/2/$value', '/v1.0/me/messages/3/$value'])
        with mock.patch.object(mailapi, 'request', side_effect=[{'mail': 'avery@example.com'}, first, second]):
            self.assertEqual(inbound.inbox(self.state), [])

    def test_pagination_cannot_redirect_the_bearer_token_and_mcp_cannot_initiate_sign_in(self):
        self.sent_request()
        storage.save(self.state)
        page = {'value': [], '@odata.nextLink': 'https://other.example.com/v1.0/me/messages'}
        with mock.patch.object(mailapi, 'request', side_effect=[{'mail': 'avery@example.com'}, page]) as api:
            with self.assertRaises(errors.Oops):
                inbound.inbox(self.state)
            with self.assertRaises(errors.Oops):
                mcp_server.call_tool('fdb_check_inbox', {})
        self.assertEqual(api.call_count, 2)
