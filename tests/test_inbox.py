"""Reading replies from the person's own mailbox, through a stand-in IMAP server."""

import contextlib
import email
import email.policy
import imaplib
import io
import json
import os
import re
from unittest import mock

from fuck_data_brokers import clock, commands, errors, inbound, mcp_server, person, records, tracker

from .support import FdbCase


def imap_heads(box, numbers, arrived=None, blank=b''):
    """What a mail server answers to a fetch of INTERNALDATE and a few header lines for a set of messages."""
    items = [b'9 (FLAGS (\\Seen))']  # servers may slip another message's flag change in first (issue #21)
    for number in numbers.split(b','):
        head = re.split(rb'\r?\n\r?\n', box[number] or blank, maxsplit=1)[0] + b'\r\n\r\n'
        stamp = imaplib.Time2Internaldate((arrived or {}).get(number, clock.now())).encode()
        items += [(number + b' (INTERNALDATE ' + stamp + b' BODY[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)] {' + str(len(head)).encode() + b'}', head), b')']
    return 'OK', items


class InboxTests(FdbCase):
    def raw_mail(self, sender, subject, body, ident=None, markup=False, headers=None):
        from email.message import EmailMessage
        message = EmailMessage()
        if sender is not None:
            message['From'] = sender
        if subject is not None:
            message['Subject'] = subject
        if ident is not None:
            message['Message-ID'] = ident
        for name, value in (headers or {}).items():
            message[name] = value
        message.set_content(body, subtype='html' if markup else 'plain')
        return bytes(message)

    def imap_server(self, boxes, calls=None):
        """A stand-in for the IMAP mailbox: `boxes` maps `ref` -> {msg_num: raw_bytes_or_None}."""
        calls = [] if calls is None else calls
        flat = {number: raw for per_ref in boxes.values() for number, raw in per_ref.items()}
        # A message whose body never comes back still has headers: its subject names the request it is filed under.
        heads = {number: raw or ('Subject: Re: ' + ref).encode() for ref, per_ref in boxes.items() for number, raw in per_ref.items()}

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                calls.append(('connect', host, ssl_context is not None))

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                calls.append(('login', user, password))
                if password != 'app-password-for-test':
                    raise imaplib.IMAP4.error('AUTHENTICATIONFAILED')

            def select(self, folder, readonly=False):
                calls.append(('select', folder, readonly))
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                calls.append(('search',) + criteria)
                return 'OK', [b' '.join(sorted(flat))]

            def fetch(self, number, what):
                calls.append(('fetch', what))
                if what.startswith('(INTERNALDATE'):
                    return imap_heads(heads, number)
                raw = flat.get(number)
                # Servers may slip another message's flag change in first, or send no body at all (issue #21).
                return 'OK', [b'9 (FLAGS (\\Seen))', (b'x', raw), b')'] if raw else [number + b' (BODY[] NIL)']

        return Mailbox, calls

    def test_replies_a_mail_rule_filed_in_another_folder_are_read_and_a_missing_folder_is_named(self):
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        filed = {b'1': self.raw_mail('Privacy Team <noreply@' + broker['email'].split('@')[1] + '>', 'Re: ' + request['subject'],
                                     'Your information has been deleted.', '<filed@example.com>')}
        # Keyed by the wire form of each name, in modified UTF-7 and quoted when the name holds a space.
        folders, selected = {'INBOX': {}, 'Brokers': {}, 'Donn&AOk-es': filed, '"Broker Replies"': {}}, []

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                self.open = None

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                folder.encode('ascii')  # imaplib sends the name as ASCII, as a real server connection does
                selected.append((folder, readonly))
                self.open = folders.get(folder)
                return ('OK', [b'1']) if self.open is not None else ('NO', [b'Mailbox does not exist'])

            def search(self, charset, *criteria):
                return 'OK', [b' '.join(sorted(self.open))]

            def fetch(self, number, what):
                if what.startswith('(INTERNALDATE'):
                    return imap_heads(self.open, number)
                return 'OK', [(b'x', self.open[number]), b')']

        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_FOLDERS', None)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'unset, only INBOX is read')
            self.assertEqual(selected, [('INBOX', True)])
            os.environ['FDB_IMAP_FOLDERS'] = 'INBOX, Brokers ,Missing,Données,Broker Replies'
            missing = []
            self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox, missing=missing)], ['done'])
            self.assertEqual(request['state'], 'done')
            self.assertEqual(selected[1:], [('INBOX', True), ('Brokers', True), ('Missing', True), ('Donn&AOk-es', True), ('"Broker Replies"', True)])
            self.assertEqual(missing, ['Missing'], 'a folder the server does not have is named, and the rest are still read')
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'a filed reply is read once')

    def test_your_copy_of_a_letter_sent_from_a_per_broker_address_is_never_read_as_their_reply(self):
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='optout.example.net')
        alias = person.for_broker(self.state['profile'], broker)['email']
        # Your Bcc copy, filed by a rule in a folder FDB_IMAP_FOLDERS names, quotes the letter: read as theirs it would answer it.
        copy = {b'1': self.raw_mail(alias, request['subject'], request['body'], '<copy@optout.example.net>')}
        folders = {'INBOX': {}, 'Requests': copy}

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                self.open = None

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                self.open = folders.get(folder)
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                return 'OK', [b' '.join(sorted(self.open))]

            def fetch(self, number, what):
                if what.startswith('(INTERNALDATE'):
                    return imap_heads(self.open, number)
                return 'OK', [(b'x', self.open[number]), b')']

        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_FOLDERS': 'INBOX,Requests'}):
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertEqual(request['state'], 'sent')

    def test_a_reply_in_the_thread_of_a_letter_counts_from_any_domain(self):
        # A broker can pass the letter to a colleague or a contractor at another domain. Their mail program answers in the
        # letter's thread (In-Reply-To, References), which only the people the letter reached can do.
        request = self.sent_request('california')
        request['sent_ids'] = ['<letter-one@example.com>']
        thread = {'In-Reply-To': '<letter-one@example.com>', 'References': '<older@example.org> <letter-one@example.com>'}
        box = {b'1': self.raw_mail('Agent <agent@contractor.example>', 'Your data', 'We found no records matching your details.', '<t1@contractor.example>', headers=thread),
               b'2': self.raw_mail('Agent <agent@contractor.example>', 'Your data', 'We have deleted it.', '<t2@contractor.example>', headers={'In-Reply-To': '<another-letter@example.com>'})}
        Mailbox, calls = self.imap_server({request['ref']: box})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(request['ref'], 'no_record')], 'a subject without the reference is still found by its thread')
        self.assertEqual(request['state'], 'no_record')
        self.assertEqual(sum(1 for call in calls if call == ('fetch', '(BODY.PEEK[])')), 1, 'mail that answers another letter is not downloaded')

    def test_a_threaded_reply_with_our_reference_from_another_domain_is_acted_on(self):
        request = self.sent_request('california')
        request['sent_ids'] = ['<letter-one@example.com>']
        thread = {'In-Reply-To': '<letter-one@example.com>'}
        box = {b'1': self.raw_mail('agent@contractor.example', 'Re: ' + request['subject'], 'Your information has been deleted.', '<t1@contractor.example>', headers=thread)}
        Mailbox, _ = self.imap_server({request['ref']: box})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['done'])
        self.assertEqual(request['state'], 'done')

    def test_a_threaded_reply_that_fails_the_providers_checks_changes_nothing(self):
        request = self.sent_request('california')
        request['sent_ids'] = ['<letter-one@example.com>']
        forged = {'Authentication-Results': 'mx.example.com; dmarc=fail header.from=contractor.example', 'In-Reply-To': '<letter-one@example.com>'}
        box = {b'1': self.raw_mail('agent@contractor.example', 'Your data', 'Your information has been deleted.', '<t1@contractor.example>', headers=forged)}
        Mailbox, _ = self.imap_server({request['ref']: box})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['unconfirmed'])
        self.assertEqual(request['state'], 'sent')

    def test_a_thread_that_names_the_letters_of_two_requests_counts_for_neither(self):
        # A contractor that handles two of your requests can answer one in a thread that also holds the other. Which one
        # it means is not known, so neither is closed, whatever order the requests are stored in.
        first, second = self.sent_request('california'), self.sent_request('california')
        first['sent_ids'], second['sent_ids'] = ['<letter-a@example.com>'], ['<letter-b@example.com>']
        thread = {'In-Reply-To': '<letter-b@example.com>', 'References': '<letter-a@example.com> <letter-b@example.com>'}
        for order in (list(self.state['requests']), list(reversed(self.state['requests']))):
            with self.subTest(order=order):
                self.state['requests'] = {ref: self.state['requests'][ref] for ref in order}
                self.state.pop('read', None)
                sent = {ref: self.state['requests'][ref] for ref in order}
                self.assertEqual(inbound.answered_ref(sent, thread['In-Reply-To'], thread['References']), '')
                self.assertEqual(inbound.answered_ref(sent, '<letter-b@example.com>'), second['ref'])
                box = {b'1': self.raw_mail('agent@contractor.example', 'Your data', 'We have deleted it.', '<t1@contractor.example>', headers=thread)}
                Mailbox, _ = self.imap_server({first['ref']: box})
                os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
                self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
                self.assertEqual((first['state'], second['state']), ('sent', 'sent'))

    def test_a_header_line_given_twice_is_read_whole(self):
        # A mail can carry References twice. Each copy is read, in the header pass and in the downloaded mail, so a thread
        # that names the letters of two requests still counts for neither (a lookup by name would give the first copy only).
        first, second = self.sent_request('california'), self.sent_request('california')
        first['sent_ids'], second['sent_ids'] = ['<letter-a@example.com>'], ['<letter-b@example.com>']
        raw = (b'From: agent@contractor.example\r\nSubject: Your data\r\nMessage-ID: <t1@contractor.example>\r\n'
               b'References: <letter-a@example.com>\r\nReferences: <letter-b@example.com>\r\n\r\nWe have deleted it.\r\n')
        Mailbox, calls = self.imap_server({first['ref']: {b'1': raw}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertEqual((first['state'], second['state']), ('sent', 'sent'))
        self.assertNotIn(('fetch', '(BODY.PEEK[])'), calls)
        sent = {first['ref']: first, second['ref']: second}
        self.assertEqual(inbound.answered_ref(sent, inbound.thread_of(email.message_from_bytes(raw, policy=email.policy.default))), '')

    def test_mail_from_before_a_redraft_in_the_same_run_leaves_the_new_letter_queued(self):
        # They give a new address, so the letter is redrafted to it. A later mail in the same run answers the old letter
        # (by its thread or by the reference in its subject); it must not record the new letter as sent.
        for subject in ('Ticket update', None):
            with self.subTest(subject=subject):
                request = self.sent_request('california')
                request['sent_ids'] = ['<letter-one@example.com>']
                domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
                thread = {'In-Reply-To': '<letter-one@example.com>'}
                box = {b'1': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'This mailbox is not monitored. Please write to privacy-team@' + domain + ' instead.', '<m1-' + request['ref'] + '@' + domain + '>', headers=thread),
                       b'2': self.raw_mail('support@' + domain, subject or 'Re: ' + request['subject'], 'We have received your privacy request. Ticket 77AB12.', '<m2-' + request['ref'] + '@' + domain + '>', headers=thread)}
                Mailbox, _ = self.imap_server({request['ref']: box})
                os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
                self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['moved', 'received'])
                self.assertEqual(request['state'], 'draft')
                self.assertIn(request['ref'], [item['ref'] for item in records.unsent(self.state)])

    def test_the_reference_in_the_subject_wins_over_the_thread(self):
        first, second = self.sent_request('california'), self.sent_request('california')
        second['sent_ids'] = ['<letter-b@example.com>']
        sender = 'privacy@' + self.state['brokers'][first['broker']]['email'].split('@')[1]
        box = {b'1': self.raw_mail(sender, 'Re: ' + first['subject'], 'We have deleted it.', '<t1@broker.example>', headers={'In-Reply-To': '<letter-b@example.com>'})}
        Mailbox, _ = self.imap_server({first['ref']: box})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.assertEqual([item['ref'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], [first['ref']])
        self.assertEqual((first['state'], second['state']), ('done', 'sent'))

    def test_a_thread_id_is_matched_only_whole(self):
        self.assertEqual(inbound.thread_ids('<A@Example.com> junk <b@example.com>', None), {'a@example.com', 'b@example.com'})
        self.assertFalse(inbound.answers_letter({'sent_ids': ['<one@example.com>']}, inbound.thread_ids('<xone@example.com>')))
        self.assertFalse(inbound.answers_letter({'sent_ids': []}, set()))

    def test_a_folder_name_goes_out_as_imap_takes_it(self):
        for name, wire in (('INBOX', 'INBOX'), ('Données', 'Donn&AOk-es'), ('A&B', 'A&-B'), ('Broker Replies', '"Broker Replies"'),
                           ('~peter/mail/日本語/台北', '~peter/mail/&ZeVnLIqe-/&U,BTFw-')):  # the last is RFC 3501's own example
            self.assertEqual(inbound.imap_folder(name), wire, name)

    def test_the_inbox_command_names_a_folder_it_could_not_find(self):
        self.sent_request('california')

        def found_nothing(state, password=None, connect=None, missing=None, found=None):
            missing.append('Brokres')
            return []

        out = io.StringIO()
        with mock.patch.object(inbound, 'inbox', found_nothing), mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test', 'FDB_IMAP_HOST': 'imap.example.com'}), \
                contextlib.redirect_stdout(out):
            commands.do_inbox(self.state)
        self.assertIn('No new replies.', out.getvalue())
        self.assertIn(inbound.MISSING_FOLDERS + 'Brokres', out.getvalue())

    def test_replies_are_read_from_the_persons_own_mailbox_without_changing_it(self):
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        draft = tracker.prepare(self.state, 1)[0]
        domain = broker['email'].split('@')[1]
        box = {b'1': self.raw_mail('Privacy Team <noreply@' + domain + '>', 'Re: ' + request['subject'], '<p>Your information <b>has&nbsp;been deleted</b>. We&#39;re done.</p>', '<one@example.com>', True),
               b'2': self.raw_mail('helper@somewhere-else.example', 'Re: ' + request['subject'], 'Please send a copy of your passport.', '<two@example.com>'),
               b'3': self.raw_mail(self.state['profile']['email'], request['subject'], 'my own letter', '<three@example.com>'),
               b'4': None}  # a match whose body never comes back
        Mailbox, calls = self.imap_server({ref: box})

        with self.assertRaises(errors.Oops, msg='a provider it does not know is said so, not guessed'):
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(calls, [])
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        with self.assertRaises(errors.Oops):
            inbound.inbox(self.state, 'wrong', Mailbox)
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['done', 'stranger'])
        self.assertEqual(request['state'], 'done', 'the reply from the broker\'s own domain was acted on; the stranger\'s was not')
        self.assertIn('somewhere-else.example', found[1]['meaning'])
        # It only looks: the folder is opened read-only, messages are peeked at, and only its own references are searched for.
        self.assertIn(('select', 'INBOX', True), calls)
        self.assertEqual({call[1] for call in calls if call[0] == 'fetch'}, {'(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES TO CC DELIVERED-TO)])', '(BODY.PEEK[])'})
        since = inbound.imap_day(request['sent_at'])
        self.assertEqual([call[1:] for call in calls if call[0] == 'search'], [('SINCE', since)], 'one search a look, for mail since the first letter; the matching is done here')
        self.assertNotIn(b'my own letter', b''.join(str(call).encode() for call in calls))
        self.assertEqual(sum(1 for call in calls if call == ('fetch', '(BODY.PEEK[])')), 3, 'only the matches are downloaded, and not your own letter')
        self.assertTrue(all(call[2] for call in calls if call[0] == 'connect'))
        self.assertNotIn(draft['ref'], str(calls))
        # A second look reads nothing twice.
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertNotIn('app-password-for-test', json.dumps(self.state))

    def test_a_bounce_and_a_reply_that_drops_the_reference_are_still_read(self):
        from email.message import EmailMessage
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')  # only the brokers below
        for n in (1, 2, 3):
            self.state['brokers']['b-' + str(n)] = {'name': 'Broker ' + str(n), 'email': 'privacy@broker' + str(n) + '.example.com', 'website': 'https://broker' + str(n) + '.example.com'}
        self.state['brokers']['b-4'] = {'name': 'Broker 1 Again', 'email': 'other@broker1.example.com', 'website': 'https://broker1.example.com'}  # once privacy@broker4, corrected
        self.state['brokers']['b-5'] = {'name': 'Free Mail Broker', 'email': 'brokerfive@freemail.example.com', 'website': ''}
        made = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        tracker.mark_sent(self.state, [r['ref'] for r in made.values()])
        dead, quiet = made['b-2'], made['b-3']
        self.state['brokers']['b-2']['website'] = ''  # no form to fall back on, so the bounce closes the request

        bounce = EmailMessage()
        bounce['From'], bounce['Subject'], bounce['Message-ID'] = 'Mail Delivery Subsystem <mailer-daemon@mail.example.com>', 'Delivery Status Notification (Failure)', '<bounce@example.com>'
        bounce.set_content("Address not found. Your message wasn't delivered to privacy@broker2.example.com because the address couldn't be found.")
        bounce.add_attachment('From: x\nSubject: ' + dead['subject'] + '\n', subtype='rfc822-headers')
        reply = EmailMessage()
        reply['From'], reply['Subject'], reply['Message-ID'] = 'privacy@broker3.example.com', 'Identity Verification Required', '<reply@example.com>'
        reply.set_content("Please respond to this email with a copy of your driver's license or passport.\n\n> Subject: " + quiet['subject'])
        # Mail from the broker's domain that does not name the request may be about something else entirely.
        receipt = EmailMessage()
        receipt['From'], receipt['Subject'], receipt['Message-ID'] = 'orders@broker3.example.com', 'Your order', '<receipt@example.com>'
        receipt.set_content('Your payment has been processed. Thank you for shopping with us.')
        # A server still trying says so in its delivery report; it has not given up.
        delay = ('From: Mail Delivery Subsystem <mailer-daemon@mail.example.com>\nSubject: Delivery Status Notification (Delay)\nMessage-ID: <delay@example.com>\n'
                 'MIME-Version: 1.0\nContent-Type: multipart/report; report-type=delivery-status; boundary="b"\n\n'
                 '--b\nContent-Type: text/plain\n\nDelivery incomplete. There was a temporary problem delivering your message to privacy@broker3.example.com. Gmail will retry for 46 more hours.\n'
                 '--b\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; mail.example.com\n\nFinal-Recipient: rfc822; privacy@broker3.example.com\nAction: delayed\nStatus: 4.4.1\n'
                 '--b\nContent-Type: text/rfc822-headers\n\nTo: privacy@broker3.example.com\nSubject: ' + quiet['subject'] + '\n--b--\n').encode()
        # Outlook's bounce carries the letter's subject, so the reference search finds it; it still must name the address in use now.
        outlook = EmailMessage()
        outlook['From'], outlook['Subject'], outlook['Message-ID'] = 'postmaster@outlook.example.com', 'Undeliverable: ' + made['b-4']['subject'], '<outlook@example.com>'
        outlook.set_content("Your message to privacy@broker4.example.com couldn't be delivered.")
        # A bounce from before the letter was sent again to a corrected address names the old address. It is not a bounce of this letter.
        old = EmailMessage()
        old['From'], old['Subject'], old['Message-ID'] = 'Mail Delivery Subsystem <mailer-daemon@mail.example.com>', 'Delivery Status Notification (Failure)', '<old-bounce@example.com>'
        old.set_content("Address not found. Your message wasn't delivered to privacy@broker4.example.com because the domain couldn't be found.")
        old.add_attachment('From: x\nTo: privacy@broker4.example.com\nSubject: ' + made['b-4']['subject'] + '\n', subtype='rfc822-headers')
        # Mail from a domain two open requests share, from a free mail domain, or from before the letter, names nobody.
        shared_domain, free, early = EmailMessage(), EmailMessage(), EmailMessage()
        for message, sender, ident in ((shared_domain, 'news@broker1.example.com', '<shared@example.com>'), (free, 'brokerfive@freemail.example.com', '<free@example.com>'),
                                       (early, 'privacy@broker3.example.com', '<early@example.com>')):
            message['From'], message['Subject'], message['Message-ID'] = sender, 'Your data has been deleted', ident
            message.set_content('Your data has been deleted.')
        box = {b'5': bytes(outlook), b'6': bytes(old), b'7': bytes(bounce), b'8': bytes(reply), b'9': bytes(receipt), b'10': delay,
               b'11': bytes(shared_domain), b'12': bytes(free), b'13': bytes(early)}
        arrived = {b'13': dead['sent_at'] - 3 * clock.DAY}  # a server's search by day can still return it
        searched, fetched = [], []

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                assert readonly
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                searched.append(criteria)
                return 'OK', [b' '.join(sorted(box, key=int)) if criteria == ('SINCE', inbound.imap_day(dead['sent_at'])) else b'']

            def fetch(self, number, what):
                fetched.append(number)
                return imap_heads(box, number, arrived) if what.startswith('(INTERNALDATE') else ('OK', [(b'x', box[number]), b')'])

        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        self.addCleanup(os.environ.pop, 'FDB_IMAP_HOST', None)
        shared = mock.patch.object(inbound, 'SHARED_MAIL', inbound.SHARED_MAIL | {'freemail.example.com'})
        shared.start()
        self.addCleanup(shared.stop)
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(dead['ref'], 'bounced'), (quiet['ref'], 'wants_id'), (quiet['ref'], 'unconfirmed'), (quiet['ref'], 'delayed')])
        self.assertEqual(dead['state'], 'bounced', 'the bounce is matched by the copy of the letter it carries')
        self.assertIn('I do not agree to send one', found[1]['answer']['body'], 'the reply that names the request only in its quote is answered like any other')
        self.assertEqual((found[2]['reads_as'], found[2]['answer']), ('done', None))
        self.assertNotIn(quiet['state'], ('done', 'bounced'), 'neither the delay nor the receipt closed the request')
        self.assertFalse({b'11', b'12', b'13'} & set(fetched[1:]), 'a shared domain, a free mail domain and mail from before the letter are not downloaded')
        self.assertEqual(len(searched), 1)
        before = len(fetched)
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'nothing is read twice')
        self.assertEqual(len(fetched) - before, 1, 'nor downloaded twice, not even a bounce of an old address: only the header list is asked for again')
        self.assertNotIn(made['b-4']['state'], ('bounced', 'form'), 'the old bounce left the corrected letter alone')
        self.assertEqual(inbound.imap_day(clock.DAY), '01-Jan-1970', 'a server dates mail in its own timezone, so the search starts a day early')

    def test_inbox_reads_multiple_headerless_messages_without_blocking_or_repeating(self):
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        box = {
            b'1': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'We have received your request. Ticket 101.', None, headers={'Date': 'Mon, 30 Nov 2026 10:00:00 +0000', 'X-Server-Tag': 'fetch-1'}),
            b'2': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'Your information has been deleted.', '   ', headers={'Date': 'Mon, 30 Nov 2026 10:05:00 +0000'}),
        }
        Mailbox, _ = self.imap_server({ref: box})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['received', 'done'])
        self.assertEqual(request['state'], 'done')
        self.assertNotIn('None', self.state['read'])
        self.assertEqual(len(self.state['read']), 2)
        self.assertTrue(all(ident.startswith('sha256:') for ident in self.state['read']))
        box[b'1'] = self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'We have received your request. Ticket 101.', None, headers={'Date': 'Mon, 30 Nov 2026 10:00:00 +0000', 'X-Server-Tag': 'fetch-2'})
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])

    def test_a_run_that_stops_partway_keeps_the_mail_it_already_read(self):
        """A mailbox that goes quiet after a refusal was read must not make the next run read that refusal again: the answer
        already sent would then count as ignored, and a second refusal and a final notice would follow."""
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        Mailbox, _ = self.imap_server({ref: {
            b'1': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], "Please respond to this email with a copy of your driver's license or passport.", '<first@example.com>'),
            b'2': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], 'We have received your request. Ticket 101.', '<second@example.com>')}})
        quiet = [b'2']  # the messages whose body the server never delivers

        class Drops(Mailbox):
            def fetch(self, number, what):
                if what == '(BODY.PEEK[])' and number in quiet:
                    raise TimeoutError('timed out')
                return super().fetch(number, what)

        os.environ['FDB_IMAP_HOST'], os.environ['FDB_SMTP_HOST'] = 'imap.example.com', 'mail.example.com'
        with self.assertRaises(TimeoutError):
            inbound.inbox(self.state, 'app-password-for-test', Drops)
        self.assertEqual(request['answers'], ['wants_id'], 'the first message was read and answered')
        self.assertEqual(request['state'], 'answered')
        self.assertEqual(self.state.get('read'), ['<first@example.com>'], 'it is recorded as read although the run stopped')
        self.assertEqual([item['label'] for item in self.state['mail']], ['answer-wants_id'])

        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            tracker.send_all(self.state, 10, 'app-password-for-test')
        self.assertEqual([str(message['To']) for message in seen['messages']], [broker['email']], 'the answer went out')
        self.assertEqual(self.state['mail'], [])

        quiet.clear()
        found = inbound.inbox(self.state, 'app-password-for-test', Drops)
        self.assertEqual([item['kind'] for item in found], ['received'], 'only the message the first run never got is read now')
        self.assertEqual(request['answers'], ['wants_id'], 'the refusal is not counted a second time')
        self.assertEqual(request['state'], 'answered')
        self.assertNotIn('notice_due', request)
        self.assertEqual(self.state['mail'], [], 'no final notice is queued')
        self.assertEqual(self.state['read'], ['<first@example.com>', '<second@example.com>'])

    def test_inbox_never_matches_empty_domains(self):
        self.person('california')
        self.state['brokers']['form-only'] = {'name': 'Form Only Broker Inc', 'email': '', 'website': 'https://formonly.example.com'}
        sheet = tracker.prepare_forms(self.state, 1)[0]
        tracker.mark_sent(self.state, [sheet['ref']])
        emailed = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [emailed['ref']])
        Mailbox, _ = self.imap_server({
            sheet['ref']: {
                b'1': self.raw_mail(None, 'Re: ' + sheet['subject'], 'Your information has been deleted.', '<no-from-form@example.com>'),
                b'2': self.raw_mail('someone@other.example.com', 'Re: ' + sheet['subject'], 'Your information has been deleted.', '<stranger-form@example.com>'),
            },
            emailed['ref']: {
                b'3': self.raw_mail(None, 'Re: ' + emailed['subject'], 'Your information has been deleted.', '<no-from-mail@example.com>'),
            },
        })
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['stranger', 'stranger', 'stranger'])
        self.assertEqual((sheet['state'], emailed['state']), ('sent', 'sent'))
        self.assertIn('an unknown address', found[0]['meaning'])

    def test_a_sender_that_only_looks_like_the_broker_changes_nothing(self):
        """The broker's address written into the name in front of <...>, or a domain that only starts like theirs, is
        someone else: such mail once closed a request as done."""
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        Mailbox, _ = self.imap_server({request['ref']: {
            b'1': self.raw_mail('"' + broker['email'] + '" <thief@collector.example.net>', 'Re: ' + request['subject'], 'We have deleted your personal information.', '<name@x.example>'),
            b'2': self.raw_mail('privacy@' + domain + '_x.collector.example.net', 'Re: ' + request['subject'], 'We have deleted your personal information.', '<alike@x.example>'),
            b'3': self.raw_mail('Their Privacy Team <PRIVACY@' + domain.upper() + '>', 'Re: ' + request['subject'], 'We have deleted your personal information.', '<real@x.example>')}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([item['kind'] for item in found], ['stranger', 'stranger', 'done'], 'only the broker\'s own address, inside <...>, is the broker')
        self.assertIn('thief@collector.example.net', found[0]['meaning'], 'the person is told who really wrote')
        self.assertEqual(request['state'], 'done')

    def test_a_bounce_is_believed_only_from_your_provider_the_broker_or_with_the_letters_id(self):
        """Anyone can write "mailer-daemon" in front of their own domain, and a bounce closes a request. So a bounce is
        believed only when it carries the ID the letter went out with, or comes from your own provider's mail server or
        from the broker's own domain. Any other is listed for you and changes nothing. Mail that cannot be read is
        listed too, and the rest is still read."""
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.org', 'Sampleville', 'CA', 'USA', 'california')
        for n in range(1, 6):  # no website, so no form: a believed bounce closes the request
            self.state['brokers']['b-' + str(n)] = {'name': 'Broker ' + str(n), 'email': 'privacy@broker' + str(n) + '.example.com', 'website': ''}
        made = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        os.environ['FDB_SMTP_HOST'] = 'mail.example.org'
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            tracker.send_all(self.state, 10, 'app-password-for-test')
        went = {message['To']: message['Message-ID'] for message in seen['messages']}
        self.assertEqual(made['b-2']['sent_ids'], [went['privacy@broker2.example.com']], 'the ID each letter went out with is kept')

        def bounce(sender, key, carries_id=False):
            to, request = self.state['brokers'][key]['email'], made[key]
            copy = 'To: ' + to + '\nSubject: ' + request['subject'] + '\n' + ('Message-ID: ' + request['sent_ids'][0] + '\n' if carries_id else '')
            return ('From: ' + sender + '\nSubject: Undelivered Mail Returned to Sender\nMessage-ID: <' + key + '@bounce.example>\nMIME-Version: 1.0\n'
                    'Content-Type: multipart/report; report-type=delivery-status; boundary="b"\n\n'
                    '--b\nContent-Type: text/plain\n\nYour message to ' + to + ' could not be delivered: the address does not exist.\n'
                    '--b\nContent-Type: message/delivery-status\n\nFinal-Recipient: rfc822; ' + to + '\nAction: failed\nStatus: 5.1.1\n'
                    '--b\nContent-Type: text/rfc822-headers\n\n' + copy + '--b--\n').encode()
        odd = ('From: privacy@broker5.example.com\nSubject: Re: ' + made['b-5']['subject'] + '\nMessage-ID: <odd@broker5.example>\n'
               'Content-Type: text/plain; charset=x-no-such-charset\n\nWe have deleted your data.\n').encode()
        Mailbox, _ = self.imap_server({'all': {
            b'1': bounce('Mail Delivery System <MAILER-DAEMON@collector.example.net>', 'b-1'),  # a stranger's, with no ID
            b'2': odd,  # a charset nobody knows: reading it raises
            b'3': bounce('Mail Delivery System <mailer-daemon@relay.elsewhere.example>', 'b-2', carries_id=True),  # someone else's server, with the ID
            b'4': bounce('Mail Delivery Subsystem <mailer-daemon@mx.example.org>', 'b-3'),  # your own provider's server
            b'5': bounce('postmaster@mx.broker4.example.com', 'b-4')}})  # the broker's own mail server
        os.environ['FDB_IMAP_HOST'] = 'imap.example.org'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(made['b-1']['ref'], 'unconfirmed'), (made['b-5']['ref'], 'unreadable'), (made['b-2']['ref'], 'bounced'),
                                                                          (made['b-3']['ref'], 'bounced'), (made['b-4']['ref'], 'bounced')])
        self.assertEqual((made['b-1']['state'], made['b-5']['state']), ('sent', 'sent'), 'the stranger\'s bounce and the mail that could not be read changed nothing')
        self.assertEqual(found[0]['reads_as'], 'bounced')
        self.assertIn('collector.example.net', found[0]['meaning'], 'the person is told who really wrote')
        self.assertIn('reply', found[1]['meaning'], 'and how to hand over what could not be read')
        self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'none of it is read twice')

    def test_a_mailbox_that_cannot_be_read_never_stops_the_scheduled_run(self):
        self.sent_request('california')
        with mock.patch.object(inbound, 'inbox', mock.Mock(side_effect=LookupError('unknown encoding: x-no-such-charset'))):
            done = tracker.routine(self.state, 1, read=True)
        self.assertTrue(any(note.startswith('Your mailbox was not read') for note in done['notes']), done['notes'])
        self.assertIn('send_page', done, 'the rest of the run still happened')

    def test_the_scheduled_run_says_what_each_mail_is(self):
        request = self.sent_request('california')
        item = {'ref': request['ref'], 'broker': 'Example Broker', 'kind': 'unconfirmed', 'answer': None, 'meaning': 'Read it yourself.'}

        def reads(state, *_, found=None, **__):
            found.append(item)
            return found
        with mock.patch.object(inbound, 'inbox', mock.Mock(side_effect=reads)):
            done = tracker.routine(self.state, 1, read=True)
        self.assertIn('Example Broker (' + request['ref'] + '): Read it yourself.', done['notes'], 'it is marked as read, so no later run shows it')

    def test_mail_read_before_the_mailbox_stops_is_still_reported(self):
        """Review R9.1: each mail is marked as read when it is read, so when a later one stops the run (a dropped line,
        a message too big to download), the ones before it are shown now: no later run reads them again."""
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        first = self.raw_mail('Privacy Team <privacy@' + domain + '>', 'Re: ' + request['subject'], 'Your information has been deleted.', '<first@example.com>')
        second = self.raw_mail('Privacy Team <privacy@' + domain + '>', 'Re: ' + request['subject'], 'One more thing.', '<second@example.com>')
        Mailbox, _ = self.imap_server({'all': {b'1': first, b'2': second}})

        class Dropped(Mailbox):
            def fetch(self, number, what):
                if number == b'2' and not what.startswith('(INTERNALDATE'):
                    raise ConnectionResetError('the line dropped')
                return super().fetch(number, what)
        os.environ['FDB_IMAP_HOST'] = 'imap.example.org'
        found = []
        with self.assertRaises(ConnectionResetError):
            inbound.inbox(self.state, 'app-password-for-test', Dropped, found=found)
        self.assertEqual([item['ref'] for item in found], [request['ref']], 'the mail read before the stop is kept for the caller')
        self.assertIn('<first@example.com>', self.state['read'], 'and it is marked as read')

        def stops(state, *_, found=None, **__):
            found.append({'ref': request['ref'], 'broker': 'Example Broker', 'kind': 'unconfirmed', 'answer': None, 'meaning': 'Read it yourself.'})
            raise OSError('Microsoft Graph sent more than 16 MiB')
        with mock.patch.object(inbound, 'inbox', mock.Mock(side_effect=stops)):
            done = tracker.routine(self.state, 1, read=True)
        self.assertIn('Example Broker (' + request['ref'] + '): Read it yourself.', done['notes'], done['notes'])
        self.assertIn('Your mailbox was not read to the end: Microsoft Graph sent more than 16 MiB', done['notes'])
        with mock.patch.object(inbound, 'inbox', mock.Mock(side_effect=stops)), mock.patch.dict(os.environ, {'FDB_SMTP_PASS': 'app-password-for-test'}):
            out = mcp_server.call_tool('fdb_check_inbox', {})
        self.assertEqual((out['new_replies'], out['stopped']), (1, 'Reading stopped after these replies: Microsoft Graph sent more than 16 MiB'))
        printed = io.StringIO()
        with mock.patch.object(inbound, 'inbox', mock.Mock(side_effect=stops)), mock.patch.object(inbound, 'imap_host', mock.Mock()), \
                mock.patch.object(commands, 'mail_password', mock.Mock(return_value='x')), contextlib.redirect_stdout(printed), self.assertRaises(OSError):
            commands.do_inbox(self.state)
        self.assertIn('Example Broker: Read it yourself.', printed.getvalue())

    def test_the_reading_server_stays_with_the_sending_servers_company(self):
        """The app password goes to the reading server, so a name that only contains "smtp" is never rewritten into
        another company's domain: mail.smtp2go.com is not mail.imap2go.com."""
        self.assertEqual(inbound.imap_host({'email': 'avery@gmail.com'}), 'imap.gmail.com')
        for sending, reading in (('smtp.gmail.com', 'imap.gmail.com'), ('smtp.mail.yahoo.com', 'imap.mail.yahoo.com'), ('smtp.mail.me.com', 'imap.mail.me.com'),
                                 ('mail.example.org', 'mail.example.org'), ('mail.smtp2go.com', 'mail.smtp2go.com'), ('smtp.smtpmail.example', 'imap.smtpmail.example')):
            os.environ['FDB_SMTP_HOST'] = sending
            self.assertEqual(inbound.imap_host({'email': 'avery@example.org'}), reading, sending)

    def test_bounce_matches_the_named_request_even_when_broker_domain_has_an_open_request_and_mixed_case(self):
        from email.message import EmailMessage
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        self.state['brokers']['b-1'] = {'name': 'First Broker', 'email': 'Privacy@Shared.Example.com', 'website': ''}
        self.state['brokers']['b-2'] = {'name': 'Second Broker', 'email': 'Other@Shared.Example.com', 'website': ''}
        made = {r['broker']: r for r in tracker.prepare(self.state, 10)}
        tracker.mark_sent(self.state, [r['ref'] for r in made.values()])
        # Bounce comes from mailer-daemon@shared.example.com and names b-2 even though b-1 shares that domain.
        bounce = EmailMessage()
        bounce['From'] = 'mailer-daemon@shared.example.com'
        bounce['Subject'] = 'Undelivered Mail Returned to Sender'
        bounce['Message-ID'] = '<shared-bounce@example.com>'
        bounce.set_content('Could not deliver to Other@Shared.Example.com.\n\nSubject: ' + made['b-2']['subject'])
        # Domain-matched reply with mixed-case broker email.
        reply = EmailMessage()
        reply['From'] = 'privacy@shared.example.com'
        reply['Subject'] = 'Your deletion request'
        reply['Message-ID'] = '<upper-domain@example.com>'
        reply.set_content('Your information has been deleted.\n\n> Subject: ' + made['b-1']['subject'])
        Mailbox, _ = self.imap_server({made['b-2']['ref']: {b'1': bytes(bounce)}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(made['b-2']['ref'], 'bounced')])
        self.assertEqual(made['b-2']['state'], 'bounced')
        self.assertEqual(made['b-1']['state'], 'sent', 'only b-2 bounced; with 1 open request left, domain match now works')
        Mailbox2, _ = self.imap_server({made['b-1']['ref']: {b'2': bytes(reply)}})
        found2 = inbound.inbox(self.state, 'app-password-for-test', Mailbox2)
        self.assertEqual([(item['ref'], item['kind']) for item in found2], [(made['b-1']['ref'], 'done')])
        self.assertEqual(made['b-1']['state'], 'done')

    def test_unreferenced_bounce_from_broker_domain_with_single_open_request_is_unconfirmed(self):
        from email.message import EmailMessage
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        self.state['brokers']['b-1'] = {'name': 'Single Broker', 'email': 'privacy@single.example.com', 'website': ''}
        req = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [req['ref']])
        bounce = EmailMessage()
        bounce['From'] = 'mailer-daemon@single.example.com'
        bounce['Subject'] = 'Undelivered Mail Returned to Sender'
        bounce['Message-ID'] = '<unreferenced-bounce@example.com>'
        bounce.set_content('Your message to privacy@single.example.com could not be delivered.')
        Mailbox, _ = self.imap_server({req['ref']: {b'1': bytes(bounce)}})
        os.environ['FDB_IMAP_HOST'] = 'imap.example.com'
        found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([(item['ref'], item['kind']) for item in found], [(req['ref'], 'unconfirmed')])
        self.assertEqual(req['state'], 'sent')
