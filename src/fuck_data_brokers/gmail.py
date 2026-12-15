"""Gmail API with a desktop OAuth client and a short-lived loopback callback."""

import base64
import hashlib
import http.server
import json
import os
import secrets
import socketserver
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from . import errors, mailapi


def encoded(data):
    return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')


def authorization(client_id, remember):
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = encoded(hashlib.sha256(verifier.encode()).digest())
    result = {}

    class Callback(http.server.BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(5)
            super().setup()

        def log_message(self, *args):
            pass  # the request line contains the code

        def do_GET(self):
            path = urlsplit(self.path)
            params = parse_qs(path.query)
            if path.path != '/' or params.get('state') != [state]:
                self.send_error(400, 'Invalid sign-in request')
                return
            result['code'] = params.get('code', [''])[0]
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write(b'Return to the terminal to check your sign-in. You can close this page.')

    class LoopbackServer(http.server.HTTPServer):
        def server_bind(self):
            # The redirect always uses the numeric loopback address. HTTPServer's
            # reverse DNS lookup can block sign-in on a machine without local DNS.
            socketserver.TCPServer.server_bind(self)
            self.server_name, self.server_port = self.server_address

    with LoopbackServer(('127.0.0.1', 0), Callback) as server:
        redirect = 'http://127.0.0.1:' + str(server.server_port) + '/'
        args = {'client_id': client_id, 'redirect_uri': redirect, 'response_type': 'code', 'state': state,
                'scope': 'https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly',
                'code_challenge': challenge, 'code_challenge_method': 'S256'}
        if remember:
            args.update(access_type='offline', prompt='consent')
        print('Open this Google sign-in link on this computer. Keep it private.\nhttps://accounts.google.com/o/oauth2/v2/auth?' + urlencode(args))
        end = time.monotonic() + 300
        server.timeout = 1
        while not result and time.monotonic() < end:
            server.handle_request()
    if not result.get('code'):
        raise errors.Oops('Google sign-in was declined or expired.')
    return {'code': result['code'], 'code_verifier': verifier, 'redirect_uri': redirect, 'grant_type': 'authorization_code'}


def google(settings, refresh=None):
    secret = os.environ.get('FDB_GMAIL_CLIENT_SECRET')
    if not secret:
        raise errors.Oops('Set FDB_GMAIL_CLIENT_SECRET from your Google desktop client registration.')
    fields = {'client_id': settings['client_id'], 'client_secret': secret}
    if refresh:
        fields.update(grant_type='refresh_token', refresh_token=refresh)
    else:
        fields.update(authorization(settings['client_id'], settings.get('remember')))
    return mailapi.request('oauth2.googleapis.com', '/token', {'Content-Type': 'application/x-www-form-urlencoded'}, urlencode(fields).encode())


class Gmail:
    host = 'gmail.googleapis.com'
    base = '/gmail/v1/users/me'

    def __init__(self, token):
        self.headers = {'Authorization': 'Bearer ' + token}
        self.address = mailapi.request(self.host, self.base + '/profile', self.headers).get('emailAddress')

    def send(self, message):
        raw = encoded(message.as_bytes(policy=message.policy.clone(linesep='\r\n')))  # the message's own folding, as SMTP sends it
        result = mailapi.request(self.host, self.base + '/messages/send', {**self.headers, 'Content-Type': 'application/json'},
                                 json.dumps({'raw': raw}).encode())
        if not result.get('id'):
            raise errors.Oops('Gmail did not confirm acceptance. Check Sent before trying again.')

    def download(self, path):
        result = mailapi.request(self.host, path + '?format=raw', self.headers, limit=24 * 1024 * 1024)
        raw = result.get('raw')
        if not isinstance(raw, str) or not raw:
            raise errors.Oops('Gmail did not return the requested message.')
        try:
            return base64.b64decode(raw + '=' * (-len(raw) % 4), altchars=b'-_', validate=True)
        except ValueError:
            raise errors.Oops('Gmail returned unreadable mail.') from None

    @mailapi.message_list
    def messages(self, since):
        query = {'labelIds': 'INBOX', 'q': 'after:' + str(max(0, int(since))), 'maxResults': 100}
        metadata = urlencode({'format': 'metadata', 'metadataHeaders': ['From', 'Subject', 'Message-ID', 'In-Reply-To', 'References', 'To', 'Cc', 'Delivered-To']}, doseq=True)
        visited = set()
        while True:
            page = mailapi.request(self.host, self.base + '/messages?' + urlencode(query), self.headers)
            for item in page.get('messages', []):
                path = self.base + '/messages/' + mailapi.message_id(item['id'])
                head = mailapi.request(self.host, path + '?' + metadata, self.headers)
                fields = {entry['name'].lower(): entry['value'] for entry in head['payload']['headers']}
                thread = mailapi.header_values(head['payload']['headers'], mailapi.THREAD)  # the letters it answers, every copy of each field
                yield (fields.get('from'), fields.get('subject'), fields.get('message-id'), int(head['internalDate']) / 1000, thread,
                       mailapi.header_values(head['payload']['headers'], mailapi.RECIPIENTS, ', '),
                       lambda path=path: self.download(path))
            token = page.get('nextPageToken')
            if not token:
                break
            if token in visited:
                raise errors.Oops('Gmail repeated a page of mail.')
            visited.add(token)
            query['pageToken'] = token
