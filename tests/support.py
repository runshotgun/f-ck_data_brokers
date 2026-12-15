"""Shared by the tests: a made-up registry, a temporary home for every test, and a stand-in mail server."""

import os
import smtplib
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fuck_data_brokers import person, registry, roster, storage, tracker


REGISTRY = (
    '﻿Broker ID,Data broker name:,"Doing Business As (DBA)\n if applicable:",Data broker primary website:,'
    'Data broker primary contact email address:,Data broker country:,'
    "Data broker's primary website that contains details on how consumers can exercise their CA Consumer Privacy rights:\n"
    + ''.join(str(n) + ',Example Broker ' + str(n) + ',,https://broker' + str(n) + '.example.com,Privacy@Broker' + str(n) + '.example.com,US,https://broker'
              + str(n) + '.example.com/privacy\n' for n in range(1, 31))
    + 'x,Not A Row,,,,,\n'
)


class FdbCase(unittest.TestCase):
    """A temporary home for every test, with the shipped platform and reported-broker lists set aside."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        env = mock.patch.dict(os.environ, {'FDB_HOME': self.folder.name})
        env.start()
        self.addCleanup(env.stop)
        for key in ('FDB_SMTP_HOST', 'FDB_SMTP_PORT', 'FDB_SMTP_SSL', 'FDB_SMTP_PASS', 'FDB_SMTP_USER', 'FDB_IMAP_HOST', 'FDB_IMAP_FOLDERS',
                    'FDB_SMTP_SECURITY', 'FDB_IMAP_PORT', 'FDB_IMAP_SECURITY', 'FDB_IMAP_SSL', 'FDB_IMAP_USER', 'FDB_IMAP_PASS', 'FDB_MAIL_CA_FILE', 'FDB_SIMPLELOGIN_API_KEY',
                    'FDB_GRAPH_ACCESS_TOKEN', 'FDB_GMAIL_ACCESS_TOKEN', 'FDB_GMAIL_CLIENT_SECRET', 'FDB_IMAP_ARCHIVE'):
            os.environ.pop(key, None)
        self.state = storage.load()
        # The tests build their own lists; the platform file shipped with the tool is used only by the tests that say so.
        self.platforms, registry.APPS_LIST = registry.APPS_LIST, Path(self.folder.name, 'no-platforms.json')
        self.more, registry.MORE_LIST = registry.MORE_LIST, Path(self.folder.name, 'no-more.json')

    def tearDown(self):
        registry.APPS_LIST, registry.MORE_LIST = self.platforms, self.more
        self.folder.cleanup()

    def person(self, place='california'):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', place)
        roster.import_registry(self.state, REGISTRY)

    def sent_request(self, place='california'):
        self.person(place)
        request = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [request['ref']])
        return request

    def mail_server(self, fail_after=None, refuse=()):
        """A stand-in for the mail provider: records what the tool does with it and sends nothing anywhere."""
        seen = {'messages': [], 'tls': None, 'login': None, 'host': None, 'implicit': False}

        class Server:
            def __init__(self, host, port, local_hostname=None, timeout=None):
                seen['host'], seen['hello'] = (host, port), local_hostname

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def starttls(self, context=None):
                seen['tls'] = context

            def login(self, user, password):
                seen['login'] = (user, password)

            def send_message(self, message):
                if fail_after is not None and len(seen['messages']) >= fail_after:
                    raise smtplib.SMTPServerDisconnected('connection lost')
                if message['To'] in refuse:  # what a server says at RCPT TO for an address it knows does not exist
                    raise smtplib.SMTPRecipientsRefused({message['To']: (550, b'5.1.1 The email account that you tried to reach does not exist')})
                seen['messages'].append(message)

        class Implicit(Server):  # SMTPS: encrypted from the first byte, so the server offers no STARTTLS
            def __init__(self, host, port, local_hostname=None, timeout=None, context=None):
                super().__init__(host, port, local_hostname, timeout)
                seen['tls'], seen['implicit'] = context, True

            def starttls(self, context=None):
                raise smtplib.SMTPNotSupportedError('STARTTLS extension not supported by server.')

        return seen, mock.patch.multiple(smtplib, SMTP=Server, SMTP_SSL=Implicit), mock.patch.object(time, 'sleep', lambda seconds: None)
