"""FDB_IMAP_ARCHIVE: each mail the inbox step lists leaves the Gmail inbox (its Inbox label), through a stand-in server."""

import imaplib
import os
import re
from unittest import mock

from fuck_data_brokers import clock, errors, inbound

from . import test_inbox
from .support import FdbCase


class ArchiveTests(FdbCase):
    raw_mail = test_inbox.InboxTests.raw_mail

    def gmail(self, messages, capabilities=('IMAP4REV1', 'X-GM-EXT-1'), store='OK'):
        """A stand-in Gmail mailbox: `messages` maps a sequence number to raw mail; its UID is 100 more."""
        calls = []

        class Mailbox:
            def __init__(self, host, ssl_context=None):
                self.capabilities = capabilities

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def login(self, user, password):
                pass

            def select(self, folder, readonly=False):
                calls.append(('select', folder, readonly))
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                return 'OK', [b' '.join(sorted(messages))]

            def fetch(self, number, what):
                calls.append(('fetch', number, what))
                if 'HEADER.FIELDS' in what:
                    items = []
                    for n in number.split(b','):
                        head = re.split(rb'\r?\n\r?\n', messages[n], maxsplit=1)[0] + b'\r\n\r\n'
                        uid = b'UID ' + str(100 + int(n)).encode() + b' ' if what.startswith('(UID') else b''
                        items += [(n + b' (' + uid + b'INTERNALDATE ' + imaplib.Time2Internaldate(clock.now()).encode() + b' BODY[HEADER.FIELDS (FROM)] {1}', head), b')']
                    return 'OK', items
                return 'OK', [(b'x', messages[number]), b')']

            def uid(self, command, *args):
                calls.append(('uid', command) + args)
                return store, [b'']

        return Mailbox, calls

    def mailbox(self):
        request = self.sent_request('california')
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        messages = {
            b'1': self.raw_mail('Privacy <privacy@' + domain + '>', 'Re: ' + request['subject'], 'Your information has been deleted.', '<acted@example.com>'),
            b'2': self.raw_mail('Billing <billing@' + domain + '>', 'Your receipt', 'Thanks for your order.', '<listed@example.com>'),
            b'3': self.raw_mail('Friend <friend@example.org>', 'Lunch?', 'See you at noon.', '<friend@example.org>'),
            b'4': self.raw_mail('Privacy <privacy@' + domain + '>', 'Re: ' + request['subject'], 'We received your request.', '<earlier@example.com>'),
            b'5': self.raw_mail('News <news@example.org>', 'Weekly news', 'Hello.', '<earlier-news@example.org>'),
        }
        # An earlier run read 4 (about the request) and 5 (not about it), with archiving off.
        self.state['read'] = ['<earlier-news@example.org>', '<earlier@example.com>']
        return request, messages

    def test_each_listed_mail_and_each_earlier_one_about_a_request_leaves_the_inbox(self):
        request, messages = self.mailbox()
        Mailbox, calls = self.gmail(messages)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes'}):
            found = inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(sorted(item['kind'] for item in found), ['done', 'unconfirmed'], 'an acted-on reply and a "read it yourself" mail')
        self.assertIn(('select', 'INBOX', False), calls)
        stores = [c for c in calls if c[0] == 'uid']
        self.assertEqual(len(stores), 1, 'one command for the folder')
        self.assertEqual(stores[0][1], 'STORE')
        self.assertEqual(sorted(stores[0][2].split(',')), ['101', '102', '104'], 'not mail about something else, read before or not')
        self.assertEqual(stores[0][3:], ('-X-GM-LABELS', '(\\Inbox)'), 'archived, never deleted')
        self.assertNotIn(('fetch', b'4', '(BODY.PEEK[])'), calls, 'mail read before is not downloaded again')

    def test_off_by_default_the_folder_is_only_looked_at(self):
        request, messages = self.mailbox()
        Mailbox, calls = self.gmail(messages)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_ARCHIVE', None)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertIn(('select', 'INBOX', True), calls)
        self.assertFalse([c for c in calls if c[0] == 'uid'])

    def test_another_server_is_refused_before_any_folder_is_opened(self):
        request, messages = self.mailbox()
        Mailbox, calls = self.gmail(messages, capabilities=('IMAP4REV1', 'MOVE'))
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes'}):
            with self.assertRaises(errors.Oops) as refused:
                inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertIn('FDB_IMAP_ARCHIVE', str(refused.exception))
        self.assertEqual(calls, [])

    def test_a_failed_archive_keeps_what_was_read_and_the_next_run_archives_it(self):
        request, messages = self.mailbox()
        Mailbox, calls = self.gmail(messages, store='NO')
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes'}):
            with self.assertRaises(errors.Oops):
                inbound.inbox(self.state, 'app-password-for-test', Mailbox)
            self.assertEqual(request['state'], 'done')
            self.assertEqual(len(inbound.take_unshown(self.state)), 2, 'still shown')
            Mailbox, calls = self.gmail(messages)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'read once')
        # Mail read before is matched by today's header rules: 102 came only by the domain rule, which takes open requests,
        # and its request is done now, so it stays (a known limit). The two that name the request leave the inbox.
        self.assertEqual(sorted([c for c in calls if c[0] == 'uid'][0][2].split(',')), ['101', '104'])
