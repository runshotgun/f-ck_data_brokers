"""FDB_IMAP_ARCHIVE: each mail the inbox step lists leaves the Gmail inbox (its Inbox label), through a stand-in server."""

import imaplib
import json
import os
import re
from unittest import mock

from fuck_data_brokers import clock, errors, inbound, storage, tracker

from . import test_inbox
from .support import FdbCase


class ArchiveTests(FdbCase):
    raw_mail = test_inbox.InboxTests.raw_mail

    def gmail(self, messages, capabilities=('IMAP4REV1', 'X-GM-EXT-1'), store='OK', folders=None):
        """A stand-in Gmail mailbox: `messages` maps a sequence number to raw mail; its UID is 100 more, its Gmail ID 9000 more. `folders` maps
        a folder name to such a map instead; `store` is the answer to each STORE, or one answer for all of them."""
        calls, open_folder, answers = [], [], list(store) if isinstance(store, (list, tuple)) else None
        folders = folders or {'INBOX': messages}
        mail = lambda: folders[open_folder[-1]]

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
                open_folder.append(folder)
                return 'OK', [b'1']

            def search(self, charset, *criteria):
                return 'OK', [b' '.join(sorted(mail()))]

            def fetch(self, number, what):
                calls.append(('fetch', number, what))
                if 'HEADER.FIELDS' in what:
                    items = []
                    for n in number.split(b','):
                        head = re.split(rb'\r?\n\r?\n', mail()[n], maxsplit=1)[0] + b'\r\n\r\n'
                        uid = b'UID ' + str(100 + int(n)).encode() + b' X-GM-MSGID ' + str(9000 + int(n)).encode() + b' ' if what.startswith('(UID') else b''
                        items += [(n + b' (' + uid + b'INTERNALDATE ' + imaplib.Time2Internaldate(clock.now()).encode() + b' BODY[HEADER.FIELDS (FROM)] {1}', head), b')']
                    return 'OK', items
                return 'OK', [(b'x', mail()[number]), b')']

            def uid(self, command, *args):
                calls.append(('uid', command) + args)
                return (answers.pop(0) if answers is not None else store), [b'']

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
        self.assertIn(('select', 'INBOX', True), calls, 'read read-only; opened to write only to archive')
        # The next run: nothing is downloaded again, and nothing is archived again (also a mail moved back by hand).
        Mailbox, calls = self.gmail(messages)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes'}):
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
        self.assertFalse([c for c in calls if c[0] == 'uid' or c[2:] == ('(BODY.PEEK[])',)])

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
        # The saved list names each one, also 102, whose header alone no longer names the request (it is done now).
        self.assertEqual(sorted([c for c in calls if c[0] == 'uid'][0][2].split(',')), ['101', '102', '104'])
        self.assertEqual(self.state['archive'], [])

    def bounce(self, sender, subject, to, ident, copy=''):
        """A delivery failure for mail sent to `to`, with `copy` as the header lines of the mail it returns."""
        return ('From: ' + sender + '\nSubject: ' + subject + '\nMessage-ID: ' + ident + '\nMIME-Version: 1.0\n'
                'Content-Type: multipart/report; report-type=delivery-status; boundary="b"\n\n'
                '--b\nContent-Type: text/plain\n\nYour message to ' + to + ' could not be delivered: the address does not exist.\n'
                '--b\nContent-Type: message/delivery-status\n\nFinal-Recipient: rfc822; ' + to + '\nAction: failed\nStatus: 5.1.1\n'
                '--b\nContent-Type: text/rfc822-headers\n\n' + (copy or 'To: ' + to + '\nSubject: Your order\n') + '--b--\n').encode()

    def test_a_bounce_of_other_mail_from_the_brokers_server_stays_new_or_read_before(self):
        # R1.1: mail you sent to another address of the broker bounced. It is not about the request and is not listed.
        request = self.sent_request('california')
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        messages = {n: self.bounce('mailer-daemon@' + domain, 'Undelivered Mail Returned to Sender', 'orders@' + domain, '<' + name + '@bounce.example>')
                    for n, name in ((b'1', 'new'), (b'2', 'earlier'))}
        self.state['read'] = ['<earlier@bounce.example>']
        Mailbox, calls = self.gmail(messages)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes'}):
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [])
            Mailbox, again = self.gmail(messages)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertFalse([c for c in calls + again if c[0] == 'uid'])

    def test_a_listed_bounce_that_names_the_request_only_inside_leaves_the_inbox_after_a_refusal_and_once_read_before(self):
        # R1.2: your provider's bounce, with a plain subject; the reference is only in the copy of your letter it returns.
        request = self.sent_request('california')
        to = self.state['brokers'][request['broker']]['email']
        copy = 'To: ' + to + '\nSubject: ' + request['subject'] + '\n'
        messages = {b'1': self.bounce('Mail Delivery Subsystem <mailer-daemon@mail.example.net>', 'Delivery Status Notification (Failure)', to, '<now@bounce.example>', copy)}
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes'}):
            Mailbox, calls = self.gmail(messages, store='NO')
            with self.assertRaises(errors.Oops):
                inbound.inbox(self.state, 'app-password-for-test', Mailbox)
            self.assertEqual(len(inbound.take_unshown(self.state)), 1, 'listed')
            Mailbox, calls = self.gmail(messages)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
            self.assertEqual([c[2] for c in calls if c[0] == 'uid'], ['101'], 'tried again')
            # The same mail read by a run before archiving was set leaves the inbox on the first run with it.
            self.state.pop('archived_earlier')
            Mailbox, calls = self.gmail(messages)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual([c[2] for c in calls if c[0] == 'uid'], ['101'])

    def test_what_was_read_is_saved_before_any_folder_changes(self):
        # R1.3: Gmail archives the reply in the first folder and refuses in the second. The reply is on record.
        request, messages = self.mailbox()
        folders = {'INBOX': {b'1': messages[b'1']}, 'Brokers': {b'2': messages[b'2']}}
        Mailbox, calls = self.gmail(None, store=['OK', 'NO'], folders=folders)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes', 'FDB_IMAP_FOLDERS': 'INBOX,Brokers'}):
            with self.assertRaises(errors.Oops):
                inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        saved = storage.load()
        self.assertEqual(saved['requests'][request['ref']]['state'], 'done')
        self.assertEqual(len(saved['unshown']), 2, 'both still shown by the next command')
        self.assertIn('<acted@example.com>', saved['read'])
        self.assertEqual([c[1] for c in calls if c[0] == 'select'], ['INBOX', 'Brokers', 'INBOX', 'Brokers'])

    def test_mail_that_reading_turns_down_stays_when_earlier_mail_is_looked_at(self):
        # R2.2: a reply in the thread of one letter that names only another broker's request is turned down when it is
        # read (Issue 113). Read before archiving was set, the earlier-mail pass makes the same checks and leaves it.
        self.person('california')
        first, other = tracker.prepare(self.state, 2)
        tracker.mark_sent(self.state, [first['ref'], other['ref']])
        first['sent_ids'] = ['<first-letter@example.com>']
        domain = self.state['brokers'][first['broker']]['email'].split('@')[1]
        messages = {b'1': self.raw_mail('Privacy <privacy@' + domain + '>', 'Your request', 'About ' + other['ref'] + ': your data has been deleted.',
                                        '<mixed@example.com>', headers={'In-Reply-To': '<first-letter@example.com>'})}
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_ARCHIVE', None)
            Mailbox, calls = self.gmail(messages)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'turned down, not listed')
            self.assertIn('<mixed@example.com>', self.state['read'])
            os.environ['FDB_IMAP_ARCHIVE'] = 'yes'
            Mailbox, calls = self.gmail(messages)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertFalse([c for c in calls if c[0] == 'uid'])
        self.assertEqual(self.state['requests'][other['ref']]['state'], 'sent', 'nothing recorded')

    def test_an_earlier_reply_that_reading_cannot_finish_stays(self):
        # R3.1: a link nobody can parse makes reading stop with an error after the mail is marked as read, so it is not
        # listed. The earlier-mail pass runs the same code and leaves it in the inbox.
        request = self.sent_request('california')
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        messages = {b'1': self.raw_mail('Privacy <privacy@' + domain + '>', 'Re: ' + request['subject'],
                                        'Please complete our privacy request form at https://[broken', '<broken-link@example.com>')}
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_ARCHIVE', None)
            Mailbox, calls = self.gmail(messages)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'not listed')
            os.environ['FDB_IMAP_ARCHIVE'] = 'yes'
            Mailbox, calls = self.gmail(messages)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertFalse([c for c in calls if c[0] == 'uid'])

    def test_the_look_at_earlier_mail_records_nothing_and_writes_no_draft(self):
        # The look runs the real reading on a copy: an earlier demand for an ID is archived, and no second answer is queued.
        request = self.sent_request('california')
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        messages = {b'1': self.raw_mail('privacy@' + domain, 'Re: ' + request['subject'], "Please respond to this email with a copy of your driver's license or passport.", '<wants-id@example.com>')}
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_ARCHIVE', None)
            Mailbox, calls = self.gmail(messages)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
            self.assertEqual([item['label'] for item in self.state['mail']], ['answer-wants_id'])
            for name in os.listdir(storage.home() / 'outbox'):  # as if you sent the drafts from your mail app
                os.remove(storage.home() / 'outbox' / name)
            before = json.dumps(self.state['requests'][request['ref']], sort_keys=True)
            os.environ['FDB_IMAP_ARCHIVE'] = 'yes'
            Mailbox, calls = self.gmail(messages)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'looked at, not listed again')
        self.assertEqual([c[2] for c in calls if c[0] == 'uid'], ['101'])
        self.assertEqual(json.dumps(self.state['requests'][request['ref']], sort_keys=True), before)
        self.assertEqual([item['label'] for item in self.state['mail']], ['answer-wants_id'])
        self.assertEqual(os.listdir(storage.home() / 'outbox'), [], 'no draft written again')

    def test_mail_that_copies_a_listed_message_id_stays(self):
        # R3.2: the list holds Gmail's own ID, so other mail with the same Message-ID header is not archived with it,
        # and a listed mail with no Message-ID leaves the inbox too.
        request, messages = self.mailbox()
        messages = {b'1': messages[b'1'], b'2': self.raw_mail('Friend <friend@example.org>', 'Lunch?', 'See you at noon.', '<acted@example.com>'),
                    b'3': self.raw_mail('Billing <billing@' + self.state['brokers'][request['broker']]['email'].split('@')[1] + '>', 'Your receipt', 'Thanks.')}
        self.state['read'] = []
        Mailbox, calls = self.gmail(messages)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes'}):
            self.assertEqual(len(inbound.inbox(self.state, 'app-password-for-test', Mailbox)), 2)
        self.assertEqual(sorted([c for c in calls if c[0] == 'uid'][0][2].split(',')), ['101', '103'])

    def test_mail_read_in_this_run_is_not_taken_for_mail_read_before(self):
        # R4.1: a reply in one folder and other mail with the same Message-ID in the next. Only the reply is listed, so
        # only it leaves the inbox: "read before" means read by an earlier run.
        request, messages = self.mailbox()
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        twin = self.raw_mail('Billing <billing@' + domain + '>', 'Your receipt', 'Thanks for your order.', '<acted@example.com>')  # listed if read alone
        folders = {'Brokers': {b'1': messages[b'1']}, 'INBOX': {b'2': twin}}
        self.state['read'] = []
        Mailbox, calls = self.gmail(None, folders=folders)
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes', 'FDB_IMAP_FOLDERS': 'Brokers,INBOX'}):
            self.assertEqual(len(inbound.inbox(self.state, 'app-password-for-test', Mailbox)), 1)
        self.assertEqual([c[2] for c in calls if c[0] == 'uid'], ['101'])

    def test_an_earlier_listed_mail_without_a_message_id_leaves_the_inbox(self):
        # R4.2: such mail is kept as read under a hash of what it says; the earlier-mail pass finds it by the same ID.
        request = self.sent_request('california')
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        messages = {b'1': self.raw_mail('Privacy <privacy@' + domain + '>', 'Re: ' + request['subject'], 'Your information has been deleted.')}
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_ARCHIVE', None)
            Mailbox, calls = self.gmail(messages)
            self.assertEqual(len(inbound.inbox(self.state, 'app-password-for-test', Mailbox)), 1, 'listed')
            os.environ['FDB_IMAP_ARCHIVE'] = 'yes'
            Mailbox, calls = self.gmail(messages)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'not listed again')
        self.assertEqual([c[2] for c in calls if c[0] == 'uid'], ['101'])

    def test_a_folder_name_fixed_later_still_gets_the_earlier_mail_pass(self):
        # R4.3: the first run with archiving names a folder the mailbox does not have; the pass waits for a run that reads all.
        request, messages = self.mailbox()

        class Typo(self.gmail(messages)[0]):
            def select(self, folder, readonly=False):
                return ('NO', [b'']) if folder == 'INOBX' else super().select(folder, readonly)

        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com', 'FDB_IMAP_ARCHIVE': 'yes', 'FDB_IMAP_FOLDERS': 'INOBX'}):
            inbound.inbox(self.state, 'app-password-for-test', Typo)
            self.assertFalse(self.state['archived_earlier'])
            os.environ['FDB_IMAP_FOLDERS'] = 'INBOX'
            Mailbox, calls = self.gmail(messages)
            inbound.inbox(self.state, 'app-password-for-test', Mailbox)
        self.assertEqual(sorted([c for c in calls if c[0] == 'uid'][0][2].split(',')), ['101', '102', '104'])
        self.assertTrue(self.state['archived_earlier'])

    def test_an_earlier_listed_mail_the_reader_could_not_take_apart_leaves_the_inbox(self):
        # R5.1: no Message-ID and a character set nobody knows: listed as unreadable and kept under a hash of all of it.
        request = self.sent_request('california')
        domain = self.state['brokers'][request['broker']]['email'].split('@')[1]
        messages = {b'1': ('From: Privacy <privacy@' + domain + '>\r\nSubject: Re: ' + request['subject'] + '\r\nMIME-Version: 1.0\r\n'
                           'Content-Type: text/plain; charset=iso-2022-cn\r\n\r\nYour information has been deleted.\r\n').encode()}
        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}):
            os.environ.pop('FDB_IMAP_ARCHIVE', None)
            Mailbox, calls = self.gmail(messages)
            self.assertEqual([item['kind'] for item in inbound.inbox(self.state, 'app-password-for-test', Mailbox)], ['unreadable'])
            os.environ['FDB_IMAP_ARCHIVE'] = 'yes'
            Mailbox, calls = self.gmail(messages)
            self.assertEqual(inbound.inbox(self.state, 'app-password-for-test', Mailbox), [], 'not listed again')
        self.assertEqual([c[2] for c in calls if c[0] == 'uid'], ['101'])
