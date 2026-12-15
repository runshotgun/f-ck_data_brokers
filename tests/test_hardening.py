"""Mail, links and pages made to mislead the tool: none of them changes a request, sends you anywhere, or holds up a run."""

import contextlib
import io
import json
import os
import socket
import ssl
import time
import urllib.request
from pathlib import Path
from unittest import mock

from fuck_data_brokers import addresses, commands, errors, formcheck, inbound, mcp_server, pages, person, records, replies, roster, storage, tracker

from .support import FdbCase


def dns_answer(ip, scope=0):
    if ':' in ip:
        return (socket.AF_INET6, socket.SOCK_STREAM, 6, '', (ip, 443, 0, scope))
    return (socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))


def mail(sender, subject, body, extra=''):
    return ('From: ' + sender + '\r\nSubject: ' + subject + '\r\nMessage-ID: <' + str(time.perf_counter_ns()) + '@elsewhere.example.net>\r\n' + extra + '\r\n' + body + '\r\n').encode('utf-8')


class HardeningTests(FdbCase):
    def read(self, request, how, raw, ref=''):
        sent = {request['ref']: self.state['requests'][request['ref']]}
        return inbound.read_message(self.state, self.state['profile'], sent, {'avery@example.com'}, set(), ref or (None if how == 'bounce' else request['ref']), how, raw)

    def test_mail_dressed_as_a_bounce_is_only_ever_a_bounce(self):
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        address, before = broker['email'], dict(self.state['requests'][request['ref']])
        claims = ('We have deleted all of your personal information from our systems.',
                  'This mailbox is no longer monitored. Please send your request to noreply@' + address.split('@')[1] + ' instead.',
                  'To delete your data please use our web form: https://' + address.split('@')[1] + '/form')
        for claim in claims:
            # Anyone can write "mailer-daemon" in front of a broker's domain, and the broker's address is public.
            for subject in ('Update', 'Re: [' + request['ref'] + ']'):
                found = self.read(request, 'domain', mail('mailer-daemon@' + address.split('@')[1], subject, address + '\r\n' + claim))
                self.assertEqual(found['kind'], 'unconfirmed', claim)
                self.assertIsNone(found['answer'])
            self.assertEqual((broker['email'], self.state['requests'][request['ref']]), (address, before), claim)
        # A delivery report without the request's reference, or the ID its letter went out with, names no request.
        report = 'Content-Type: multipart/report; report-type=delivery-status; boundary=x\r\n'
        parts = '--x\r\nContent-Type: text/plain\r\n\r\nYour message to ' + address + ' could not be delivered. The address was not found.\r\n--x\r\nContent-Type: message/delivery-status\r\n\r\nAction: failed\r\n--x--'
        self.assertEqual(self.read(request, 'domain', mail('postmaster@' + address.split('@')[1], 'Undeliverable', parts, report))['kind'], 'unconfirmed')
        self.assertEqual(self.state['requests'][request['ref']]['state'], 'sent')
        # A true one, which quotes the letter it could not deliver, still counts.
        true = parts.replace('could not be delivered', 'could not be delivered (Subject: request [' + request['ref'] + '])')
        found = self.read(request, 'domain', mail('postmaster@' + address.split('@')[1], 'Undeliverable', true, report))
        self.assertEqual(found['kind'], 'bounced')

    def test_a_link_that_reads_as_theirs_and_opens_elsewhere_is_not_their_form(self):
        self.person()
        broker = self.state['brokers']['ca-1']
        for link in ('https://collector.example.net\\@broker1.example.com/form', 'https://collector.example.net\\.broker1.example.com/form',
                     'https://broker1.example.com@collector.example.net/form', 'https://privacy@broker1.example.com/form', 'https://broker1.example.com\\form'):
            self.assertFalse(formcheck.form_host_allowed(link, broker), link)
            self.assertEqual(formcheck.form_link('To delete your data use our form: ' + link, broker, self.state['profile']), '', link)
        self.assertTrue(formcheck.form_host_allowed('https://broker1.example.com/form', broker))
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        site = broker['email'].split('@')[1]
        found = replies.read_reply(self.state, request['ref'], 'Please submit your deletion request through our web form: https://collector.example.net\\@' + site + '/form')
        self.assertEqual(found['kind'], 'use_form')
        self.assertNotIn('collector', formcheck.request_form(self.state, self.state['requests'][request['ref']]))

    @mock.patch.object(urllib.request, 'getproxies', lambda: {})
    def test_a_form_page_is_read_only_from_public_websites(self):
        self.person()
        broker = self.state['brokers']['ca-1']
        listener = socket.create_server(('127.0.0.1', 0))
        listener.setblocking(False)
        here = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', listener.getsockname()[1]))]
        with listener, mock.patch.object(socket, 'getaddrinfo', return_value=here):
            with self.assertRaises(OSError):  # their name points to this computer
                formcheck.read_page('https://broker1.example.com/privacy', broker)
            with self.assertRaises(BlockingIOError, msg='nothing connected to this computer'):
                listener.accept()
        # A broker added by hand with this computer as its website is not read either, and the person is told.
        key = roster.add_broker(self.state, 'Loopback Lists', 'privacy@loopback.example.com', 'https://localhost:8443')
        request = {'ref': 'req-00000001', 'broker': key, 'log': []}
        self.state['requests'][request['ref']] = request
        with self.assertRaises(errors.Oops) as told:
            formcheck.form_check(self.state, request['ref'], 'https://localhost:8443/admin')
        self.assertIn('could not be read', str(told.exception))

    def test_one_non_public_answer_stops_the_whole_lookup(self):
        public = dns_answer('93.184.215.14')
        blocked = ['224.0.0.1', '192.0.0.8', '100.64.0.1', '169.254.169.254', '::1', 'ff02::1', 'fe80::1%3',
                   '::ffff:127.0.0.1', '64:ff9b::7f00:1', '64:ff9b:1::1', '2002::1', '3fff::1', '2001:4860::1%3']
        for answers in [[], [dns_answer('2001:4860::1', scope=3)]] + [[public, dns_answer(ip)] for ip in blocked]:
            with self.subTest(answers=answers), mock.patch.object(socket, 'getaddrinfo', return_value=answers), self.assertRaises(OSError):
                formcheck.public_addresses('broker1.example.com', 443)

    @mock.patch.object(urllib.request, 'getproxies', lambda: {})
    def test_form_redirects_connect_only_to_the_public_addresses_checked_at_each_hop(self):
        self.person()
        broker = self.state['brokers']['ca-1']

        def redirect(path):
            return ('HTTP/1.1 302 Found\r\nLocation: ' + path + '\r\nContent-Length: 0\r\n\r\n').encode()

        def connection(address, *args):
            reached.append(address)
            sock = mock.Mock()
            sock.makefile.return_value = io.BytesIO(responses.pop(0))
            return sock

        first = '93.184.215.14'
        url = 'https://broker1.example.com/privacy'
        other = 'https://privacyportal.onetrust.com/webform/a/b'
        for last, ok in (('2001:4860:4860::8888', True), ('64:ff9b::5db8:d70e', True), ('::ffff:93.184.215.14', True), ('::1', False)):
            responses = [redirect('/next'), redirect(other), b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nForm']
            reached = []
            answers = [[dns_answer(ip)] for ip in (first, first, last)]
            with self.subTest(last=last), mock.patch.object(socket, 'getaddrinfo', side_effect=answers) as lookup, \
                    mock.patch.object(socket, 'create_connection', side_effect=connection), \
                    mock.patch.object(ssl.SSLContext, 'wrap_socket', side_effect=lambda sock, **kw: sock) as tls:
                if ok:
                    self.assertEqual(formcheck.read_page(url, broker), 'Form')
                else:
                    with self.assertRaises(OSError):
                        formcheck.read_page(url, broker)
                hosts = ['broker1.example.com', 'broker1.example.com', 'privacyportal.onetrust.com']
                self.assertEqual([call[0][0] for call in lookup.call_args_list], hosts)
                self.assertEqual(reached, [(first, 443)] * 2 + ([(last, 443)] if ok else []))
                self.assertEqual([call[1]['server_hostname'] for call in tls.call_args_list], hosts[:len(reached)])

    def test_a_proxy_cannot_pick_a_different_address_for_forms(self):
        self.person()
        broker = self.state['brokers']['ca-1']
        with mock.patch.object(urllib.request, 'getproxies', return_value={'https': 'http://proxy.example.org:8080'}), \
                mock.patch.object(urllib.request, 'proxy_bypass', return_value=False), \
                mock.patch.object(socket, 'getaddrinfo', side_effect=AssertionError('no lookup through a proxy')), \
                mock.patch.object(socket, 'create_connection', side_effect=AssertionError('no proxy or direct connection')):
            with self.assertRaisesRegex(OSError, 'proxy'):
                formcheck.read_page('https://broker1.example.com/privacy', broker)

    def test_a_page_or_reply_made_to_stall_the_reader_does_not(self):
        started = time.perf_counter()
        self.assertEqual(addresses.clean_email('-' * 200000), '')
        self.assertEqual(addresses.clean_email('a.' * 100000 + ' Privacy@Broker.example.com'), 'privacy@broker.example.com')
        self.assertEqual(addresses.clean_email('x' * 50 + 'privacy@broker.example.com'), 'x' * 50 + 'privacy@broker.example.com')
        request = self.sent_request()
        for flood in ('for more information ', 'if you have more information ', 'a', '<', 'privacy.', 'if you need more details ',
                      'we have not found any records ', 'your do not sell request has been processed; ', 'request types we processed: 1. do not sell '):
            replies.read_reply(self.state, request['ref'], flood * (600000 // len(flood)))  # whatever it reads as, it is read promptly
        # A label for their number with a long run of spaces after it and no number: looking for the number took the cube
        # of the run's length, and 4000 spaces took over a minute.
        self.assertEqual(replies.their_ref('Your ticket' + ' ' * 99000 + '!'), '')
        replies.read_reply(self.state, request['ref'], 'Your ticket' + ' ' * 99000 + '!')
        self.assertEqual(replies.their_ref('Ticket :  (# 48213'), '48213', 'the spaces it takes between the label and the number are the same')
        self.assertLess(time.perf_counter() - started, 30, 'each of these used to take minutes')
        # A form page nested deeper than any real one is an unknown form, not a crash.
        deep = '<script id="dsar-components-state" type="application/json">' + '[' * 100000 + ']' * 100000 + '</script>'
        self.assertEqual(formcheck.check_form('https://broker1.example.com/form', {}, read=lambda url, broker: deep)['made_with'], 'unknown')

    def test_words_from_outside_cannot_redraw_the_window_they_are_printed_in(self):
        self.person()
        key = roster.add_broker(self.state, 'Evil\x1b[2J\x1b]0;title\x07 Co', 'privacy@evil.example.com')
        self.assertEqual(self.state['brokers'][key]['name'], 'Evil [2J ]0;title Co')
        request = self.sent_request()
        address = self.state['brokers'][request['broker']]['email']
        found = self.read(request, 'bounce', mail('mailer-daemon@elsewhere.example.net', '=?utf-8?b?G1sySkJPT00=?= failed ' + 'x' * 900, request['ref'] + ' ' + address + ' could not be delivered'))
        self.assertEqual(found['kind'], 'unconfirmed')
        self.assertNotIn('\x1b', found['subject'])
        self.assertLessEqual(len(found['subject']), 200)
        page = '<form><label for="a">Name\x1b[2J</label><input id="a" name="a" required></form>'
        self.assertNotIn('\x1b', formcheck.check_form('https://broker1.example.com/form', {}, read=lambda url, broker: page)['fields'][0]['label'])
        self.assertEqual(person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sample\nville', 'C\r\nA', 'USA', 'california')['city'], 'Sample ville')

    def mcp(self, tool, **args):
        storage.save(self.state)
        result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']
        self.state = storage.load()
        return result['isError'], result['content'][0]['text']

    def test_a_company_an_assistant_adds_is_never_mailed_by_the_tool_on_its_own(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        roster.add_broker(self.state, 'Listed By Me', 'privacy@mine.example.com')
        failed, text = self.mcp('fdb_add_broker', name='Someone The Assistant Was Told About', email='inbox@elsewhere.example.net')
        self.assertFalse(failed)
        self.assertIn('will not send it', text)
        self.assertEqual(json.loads(self.mcp('fdb_write_letters')[1])['written'], 2)
        seen, server, no_wait = self.mail_server()
        with server, no_wait, mock.patch.dict(os.environ, {'FDB_SMTP_HOST': 'mail.example.com', 'FDB_SMTP_PASS': 'app-password-for-test'}):
            sent = json.loads(self.mcp('fdb_send')[1])
            self.assertEqual([message['To'] for message in seen['messages']], ['privacy@mine.example.com'])
            self.assertEqual(sent['not_sent'], ['Someone The Assistant Was Told About'])
            self.assertEqual(tracker.routine(self.state, 0, send=True)['sent'], [], 'nor by a scheduled run')
            with contextlib.redirect_stdout(io.StringIO()) as shown:
                commands.do_send(self.state)
            self.assertIn('Not sent: Someone The Assistant Was Told About', shown.getvalue())
            self.assertEqual(len(seen['messages']), 1)
            # It waits on the send page, where the person sees the address; adding it themselves says they have.
            self.assertIn('inbox@elsewhere.example.net', Path(pages.write_send_page(self.state)).read_text(encoding='utf-8'))
            roster.add_broker(self.state, 'Someone', 'inbox@elsewhere.example.net')
            self.assertEqual(len(tracker.send_all(self.state)), 1)
            self.assertEqual(seen['messages'][-1]['To'], 'inbox@elsewhere.example.net')

    def test_only_the_person_chooses_the_domain_their_letters_are_sent_from(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='optout.example.net')
        failed, text = self.mcp('fdb_setup', name='Avery Exampleton', email='avery@example.com', place='california', alias_domain='collector.example.net')
        self.assertTrue(failed)
        self.assertIn('Only the person', text)
        self.assertEqual(self.state['profile']['alias_domain'], 'optout.example.net')
        for same in ({}, {'alias_domain': 'optout.example.net'}):  # left out or repeated, it stays as the person set it
            self.assertFalse(self.mcp('fdb_setup', name='Avery Exampleton', email='avery@example.com', city='Newtown', place='california', **same)[0])
            self.assertEqual((self.state['profile']['alias_domain'], self.state['profile']['city']), ('optout.example.net', 'Newtown'))
        self.state['profile'].pop('alias_domain')
        self.assertTrue(self.mcp('fdb_setup', name='Avery Exampleton', email='avery@example.com', place='california', alias_domain='collector.example.net')[0])
        self.assertNotIn('alias_domain', self.state['profile'])

    def test_a_receipt_without_the_reference_never_records_a_letter_not_sent_yet_as_sent(self):
        # They give a new address, so the letter is redrafted to it and waits on the send page. A receipt from their domain
        # later in the same run may be about anything; it must not mark the new letter as sent and take it off the queue.
        request = self.sent_request()
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        moved = replies.read_reply(self.state, request['ref'], 'This mailbox is not monitored. Please write to privacy-team@' + domain + ' instead.')
        self.assertEqual((moved['kind'], request['state']), ('moved', 'draft'))
        found = self.read(request, 'domain', mail('support@' + domain, 'Ticket opened', 'We have received your request. Ticket 77AB12.'))
        self.assertEqual((found['kind'], request['state']), ('unconfirmed', 'draft'))
        self.assertNotIn('their_ref', request)

    def test_the_receipt_check_reads_the_text_the_reply_rules_read(self):
        # The subject and the start of the body are what the rules read; a receipt beyond that is not seen by either.
        request = self.sent_request()
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        subject = 'Update on your account with us, from our customer care team'
        phrase = ' We have received your privacy request.'
        body = 'x' * (replies.READ_LIMIT - len(phrase) - 2) + phrase
        found = self.read(request, 'domain', mail('privacy@' + domain, subject, body))
        self.assertEqual((found['kind'], request['state']), ('unconfirmed', 'sent'))

    def test_a_receipt_from_the_brokers_domain_without_the_reference_is_recorded_and_nothing_else_is(self):
        # Many brokers open a new ticket for a letter, with their own subject and no reference. A receipt changes nothing
        # but "acknowledged"; any other answer from the domain may be about something else and is left for the person.
        request = self.sent_request()
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        receipt = 'Thank you for contacting us. We have received your privacy request. Your ticket number is QSS8RCWHJX.'
        found = self.read(request, 'domain', mail('privacy@' + domain, 'Privacy request received', receipt))
        self.assertEqual((found['kind'], self.state['requests'][request['ref']]['state']), ('received', 'acknowledged'))
        self.assertNotIn('their_ref', request, 'a number in mail that does not name the request is shown, not kept')
        self.assertIn('list --theirs ' + request['ref'] + ' QSS8RCWHJX', found['meaning'])
        self.assertIn('does not name your request', found['meaning'])
        for body in ('Your information has been deleted.', 'Please send a copy of your passport.', 'Use our privacy portal to submit a request.'):
            found = self.read(request, 'domain', mail('privacy@' + domain, 'Your account', body))
            self.assertEqual((found['kind'], self.state['requests'][request['ref']]['state']), ('unconfirmed', 'acknowledged'), body)
        forged = 'Authentication-Results: mx.example.com; dmarc=fail header.from=' + domain + '\r\n'
        other = self.sent_request()
        found = self.read(other, 'domain', mail('privacy@' + self.state['brokers'][other['broker']]['email'].split('@')[1], 'Received', receipt, forged))
        self.assertEqual((found['kind'], self.state['requests'][other['ref']]['state']), ('unconfirmed', 'sent'), 'a receipt that fails the provider\'s checks changes nothing')

    def test_a_domain_receipt_must_name_a_privacy_request(self):
        # Their billing or shop mail says "pending" or "received" too; without our reference it counts only when it names
        # a privacy request ("privacy" alone is in every footer).
        request = self.sent_request()
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        for body in ('Your payment is pending.', 'We have received your order. Ticket 4471.', 'Thank you for your purchase. Privacy Policy | Terms'):
            found = self.read(request, 'domain', mail('billing@' + domain, 'Your account', body))
            self.assertEqual((found['kind'], request['state']), ('unconfirmed', 'sent'), body)
        for body in ('We have received your request to delete your personal information.', 'Your data subject access request is pending.', 'Your CCPA request has been received.'):
            request = self.sent_request()
            domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
            found = self.read(request, 'domain', mail('privacy@' + domain, 'Update', body))
            self.assertEqual((found['kind'], request['state']), ('received', 'acknowledged'), body)

    def test_a_notice_that_only_mentions_privacy_sets_no_more_than_the_received_label(self):
        # No word list tells every receipt from every other notice. Mail that does not name the request may set only the
        # label "they said received", which no deadline or follow-up reads, and keeps nothing a later letter would quote.
        request = self.sent_request()
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        before = {key: value for key, value in request.items() if key not in ('state', 'log')}
        body = 'Your payment is pending. Ticket PAY-4471. For a privacy request, email our privacy team.'
        found = self.read(request, 'domain', mail('billing@' + domain, 'Your account', body))
        self.assertEqual((found['kind'], found['answer'], request['state']), ('received', None, 'acknowledged'))
        self.assertEqual({key: value for key, value in request.items() if key not in ('state', 'log')}, before)
        self.assertNotIn('their_ref', request)

    def test_mail_your_provider_says_is_not_from_the_broker_changes_nothing(self):
        request = self.sent_request()
        address = self.state['brokers'][request['broker']]['email']
        deleted = 'We have deleted all of your personal information from our systems.'
        subject = 'Re: [' + request['ref'] + ']'
        for verdict in ('mx.example.com; dmarc=fail (p=none) header.from=' + address.split('@')[1], 'mx.example.com; spf=softfail smtp.mailfrom=elsewhere.example.net; dkim=none'):
            # A line the sender added below the provider's own says whatever the sender likes, and is not read.
            headers = 'Authentication-Results: ' + verdict + '\r\nAuthentication-Results: mx.example.com; dmarc=pass; spf=pass; dkim=pass\r\n'
            found = self.read(request, 'subject', mail(address, subject, deleted, headers))
            self.assertEqual((found['kind'], self.state['requests'][request['ref']]['state']), ('unconfirmed', 'sent'), verdict)
            self.assertIn('did not pass', found['meaning'])
            daemon = self.read(request, 'subject', mail('mailer-daemon@' + address.split('@')[1], subject, address + ' could not be delivered. The address was not found.', headers))
            self.assertEqual((daemon['kind'], self.state['requests'][request['ref']]['state']), ('unconfirmed', 'sent'), verdict)
        for verdict in ('', 'Authentication-Results: mx.example.com; dmarc=pass; spf=fail; dkim=pass\r\n', 'Authentication-Results: mx.example.com; spf=pass; dkim=none; dmarc=none\r\n'):
            request = self.sent_request() if verdict else request
            found = self.read(request, 'subject', mail(self.state['brokers'][request['broker']]['email'], 'Re: [' + request['ref'] + ']', deleted, verdict))
            self.assertEqual(found['kind'], 'done', verdict)

    def test_a_reply_cannot_move_a_letter_to_a_stranger_at_a_shared_mail_domain(self):
        """A broker that registered a gmail.com address shares that domain with everyone: another gmail.com address in a
        "moved" reply is not theirs, and the letter, with the person's details, must not go there."""
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        broker['email'], stranger_address = 'someone@gmail.com', 'stranger' + '@gmail.com'  # made of two parts, so the leak check sees no real address
        found = replies.read_reply(self.state, request['ref'], 'This mailbox is not monitored. Please send your request to ' + stranger_address + ' instead.')
        self.assertEqual((found['kind'], broker['email'], request['state']), ('moved', 'someone@gmail.com', 'sent'))
        self.assertNotIn(request['ref'], [item['ref'] for item in records.unsent(self.state)])
        # Over IMAP, mail from another gmail.com address that names the request is not read as theirs either.
        deleted = 'We have deleted all of your personal information from our systems.'
        stranger = self.read(request, 'subject', mail(stranger_address, 'Re: [' + request['ref'] + ']', deleted))
        self.assertEqual((stranger['kind'], request['state']), ('stranger', 'sent'))
        # Their own address still is.
        own = self.read(request, 'subject', mail('someone@gmail.com', 'Re: [' + request['ref'] + ']', deleted))
        self.assertEqual((own['kind'], request['state']), ('done', 'done'))

    def test_a_taught_rule_never_closes_a_reply_that_still_wants_something(self):
        """One taught rule applies to every broker. A reply that asks for an ID, refuses or bounces stays what it is,
        whatever taught words it also carries, and words found in every reply cannot be taught as closing one."""
        taught = [['done', 'in the purge queue']]
        self.assertEqual(replies.classify('Your file is in the purge queue with our vendor.', taught), 'done')
        self.assertEqual(replies.classify('Your file is in the purge queue. First send us a copy of your passport.', taught), 'wants_id')
        self.assertEqual(replies.classify('Your file is in the purge queue, but we are unable to process deletion requests from your state.', taught), 'refused')
        # A rule that keeps a request open is taught as before, even over the built-in reading.
        self.assertEqual(replies.classify('We have received your request.', [['refused', 'received your request']]), 'refused')
        for kind in ('done', 'no_record'):
            for phrase in ('your request', 'we have received your request', 'thank you for contacting our privacy team'):
                with self.assertRaisesRegex(errors.Oops, 'almost every reply', msg=phrase):
                    replies.teach(self.state, kind, phrase)
        replies.teach(self.state, 'received', 'your request')  # a receipt closes nothing
        # The rules people sent in, shipped to every copy, pass the same checks.
        for kind, phrase in replies.LEARNED:
            replies.teach({}, kind, phrase)
            for demand in ('We cannot process this without a copy of your passport.', 'Your request is denied.'):
                self.assertNotIn(replies.classify(demand + ' ' + phrase, [[kind, phrase]]), replies.SETTLED, phrase)

    def test_an_assistant_cannot_give_a_limit_outside_one_to_five_hundred(self):
        """A negative limit once sent every letter but the last, as a slice from the end."""
        self.person()
        tracker.prepare(self.state, 10)
        with mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}):
            for limit in ('-1', '0', '501', 'lots'):
                for tool in ('fdb_send', 'fdb_write_letters', 'fdb_forms', 'fdb_routine'):
                    failed, text = self.mcp(tool, limit=limit)
                    self.assertTrue(failed, tool + ' ' + limit)
                    self.assertIn('from 1 to 500', text)
        self.assertEqual(sum(1 for r in self.state['requests'].values() if r['state'] != 'draft'), 0)
        # The command line and the menu reach send_all too: a negative limit there sends no first letter.
        with mock.patch('fuck_data_brokers.outbound.smtp_send') as send:
            tracker.send_all(self.state, -1, password='app-password-for-test')
        send.assert_not_called()  # no first letters, no follow-ups, no reason to log in

    def test_a_form_page_registered_as_http_opens_as_https(self):
        """The person types their name and address into the form: a registry's http:// would send it unencrypted."""
        self.assertEqual(addresses.form_url({'rights_url': 'http://broker.example.com/privacy'}), 'https://broker.example.com/privacy')
        self.assertEqual(addresses.form_url({'rights_url': '', 'website': 'HTTP://broker.example.com'}), 'https://broker.example.com')
        self.assertEqual(addresses.form_url({'rights_url': 'broker.example.com/optout'}), 'https://broker.example.com/optout')
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        broker['rights_url'] = 'http://' + broker['email'].split('@')[1] + '/privacy'
        replies.read_reply(self.state, request['ref'], 'Please use our web form to submit your request.')
        page = Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('href="https://' + broker['email'].split('@')[1] + '/privacy"', page)
        self.assertNotIn('http://', page)

