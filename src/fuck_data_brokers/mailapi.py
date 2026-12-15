"""Bounded HTTPS calls to mail providers. Never forward credentials on redirects."""

import http.client
import json
import ssl
from urllib.parse import quote

from . import errors


def message_id(value):
    if not isinstance(value, str) or not value or value in ('.', '..'):
        raise errors.Oops('The provider returned an invalid message ID. Stopped reading mail.')
    return quote(value, safe='')


THREAD, RECIPIENTS = ('in-reply-to', 'references'), ('to', 'cc', 'delivered-to')


def header_values(headers, names, sep=' '):
    """Every value of the named fields in a provider's list of header names and values, in one line. A mail can carry a
    field twice; each copy is kept, so a thread that names the letters of two requests is seen as such. Address fields
    are joined with ", " so they read as one address list."""
    return sep.join(str(entry.get('value') or '') for entry in headers or () if str(entry.get('name') or '').lower() in names)


def message_list(read):
    """Turn incomplete provider metadata into a brief error without exposing mail or sign-in data."""
    def checked(client, since):
        try:
            for sender, subject, ident, arrived, thread, recipients, download in read(client, since):
                if not all(value is None or isinstance(value, str) for value in (sender, subject, ident, thread, recipients)):
                    raise ValueError()
                yield sender, subject, ident, arrived, thread or '', recipients or '', download
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            raise errors.Oops('Unexpected message details from ' + client.host + '. Stopped reading mail.') from None
    return checked


class TooLarge(errors.Oops):
    """A response over the size limit: for one message, the reader lists it once and reads the rest."""


class Rejected(errors.Oops):
    def __init__(self, service, status, body):
        self.status = status
        self.code = ''
        try:
            value = json.loads(body)
            if isinstance(value, dict) and isinstance(value.get('error'), str):
                self.code = value['error']
        except (ValueError, RecursionError):
            pass
        super().__init__(service + ' refused the request (HTTP ' + str(status) + '). Check your settings and permissions.')


def request(host, path, headers, body=None, expect=(200,), raw=False, limit=1024 * 1024):
    # Only the host and the status appear in errors. A response or URL can contain mail or a credential.
    connection = http.client.HTTPSConnection(host, timeout=45, context=ssl.create_default_context())
    try:
        connection.request('GET' if body is None else 'POST', path, body, headers)
        response = connection.getresponse()
        data = response.read(limit + 1)
        if response.status not in expect:
            raise Rejected(host, response.status, data[:8192])
        if len(data) > limit:
            raise TooLarge('Response from ' + host + ' was too large.')
        if raw:
            return data
        value = json.loads(data)
        if isinstance(value, dict):
            return value
    except (http.client.HTTPException, OSError, ValueError, RecursionError):
        raise errors.Oops('Could not complete the request to ' + host + '. Check your connection and any sent mail before retrying.') from None
    finally:
        connection.close()
    raise errors.Oops('Unexpected response from ' + host + '.')
