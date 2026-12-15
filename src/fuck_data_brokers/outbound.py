"""Sending through your own mailbox: drafts on disk, and SMTP with an app password or Bridge password."""

import email
import email.header
import email.policy
import email.utils
import re
import smtplib
import ssl
import time
from email.message import EmailMessage

from . import addresses, errors, mailsettings, person, storage


SMTP_HELP = ('Sending from here uses your own free mailbox. Create an "app password" in your email account\'s security settings '
             '(the provider needs two-step sign-in turned on first), then run "send" and paste it when asked. It is saved only if you choose setup --mail smtp --remember. '
             'For a provider it does not know, "send" asks for the sending server too, with an optional :port (FDB_SMTP_HOST skips that question; add FDB_SMTP_PORT=465 if the server only takes encrypted connections there). No app password? Use the send page instead; it needs nothing.')


def smtp_host(profile):
    return mailsettings.endpoint(profile, 'SMTP')['host']


# Your own provider refusing to send more is not a dead broker address (issue 139). Posteo answers a new account's 51st
# email in an hour with "521 Spamschutz: Der Versand ist auf 50 E-Mails pro Stunde begrenzt" at the recipient, the same
# step at which a server says an address does not exist. A temporary refusal (4xx) or one that speaks of a limit stops the
# run with nothing marked; what went out before it is recorded, and the rest go on the next run.
LIMIT_WORDS = r'limit|begrenzt|quota|\brate\b|too many|exceed|try again later|temporar|throttl'


class SendingLimit(smtplib.SMTPResponseException):
    """The provider refused to send this email now; it says nothing about the broker's address."""


def sending_limit(answer):
    code, text = answer if isinstance(answer, tuple) and len(answer) == 2 else (0, b'')
    text = text.decode('utf-8', 'replace') if isinstance(text, bytes) else str(text)
    return 400 <= (code or 0) < 500 or bool(re.search(LIMIT_WORDS, text, re.I))


def limited(problem):
    """Whether an error from the mail server is the provider's sending limit."""
    if isinstance(problem, smtplib.SMTPRecipientsRefused):
        return bool(problem.recipients) and all(sending_limit(answer) for answer in problem.recipients.values())
    return isinstance(problem, smtplib.SMTPResponseException) and sending_limit((problem.smtp_code, problem.smtp_error))


def check_sign_in(profile):
    """Outlook.com, Hotmail and Live take only Microsoft's own sign-in (Modern Auth, OAuth2), never a password or an app
    password: https://support.microsoft.com/office/d088b986-291d-42b8-9564-9c414e2aa040 (issue 52). Say so before
    asking for a password the mailbox refuses whatever it is."""
    if smtp_host(profile) == mailsettings.FREE_MAIL['outlook.com']:
        raise errors.Oops('Outlook.com, Hotmail and Live mailboxes take only Microsoft\'s own sign-in, not a password or app password, '
                   'so use setup --mail graph for Microsoft sign-in or use the send page.')


class MailPolicy(email.policy.EmailPolicy):
    """The standard policy, except for a Subject with letters outside ASCII. Python 3.8 to 3.12 fold such a subject as
    "from Avery \\n =?utf-8?q?M=C3=A9nard?=": the space left at the end of the line and the fold make two spaces, and mail
    apps show "Avery  Ménard". email.header writes the whole subject as encoded words (RFC 2047) instead, whose fold
    readers drop. With SMTPUTF8 (utf8=True) the subject goes as UTF-8 and the standard folding is kept."""

    def encoded_subject(self, name, value):
        return name.lower() == 'subject' and not self.utf8 and not str(value).isascii()

    def fold(self, name, value):
        if self.encoded_subject(name, value):
            return name + ': ' + email.header.Header(str(value), 'utf-8', header_name=name).encode(linesep=self.linesep) + self.linesep
        return super().fold(name, value)

    def fold_binary(self, name, value):
        return self.fold(name, value).encode('ascii') if self.encoded_subject(name, value) else super().fold_binary(name, value)


POLICY = MailPolicy()


def make_email(profile, to, subject, body, cte=None, host=None):
    message = EmailMessage(policy=POLICY)
    (message['From'], reply_to), message['To'], message['Subject'] = sending(profile, host), to, subject
    if reply_to:  # a plus word: the letter goes from one address, and the broker's reply to one of its own
        message['Reply-To'] = reply_to
    message.set_content(body, cte=cte)
    return message


def write_draft(profile, to, subject, body, ref, label):
    # A draft is written as plain text, with none of the quoted-printable "=" line breaks that some mail programs
    # misread, showing "eras=re" for "erasure" (issue 53). Mail the tool sends itself is still encoded for the wire.
    # A draft is sent by your mail app, from its own account, so it carries the From the letter asks for: the host rule
    # (MAILBOX_ONLY) is for the tool's own sends, and the host can change after the draft is written.
    path = storage.outbox(ref + '-' + label + '.eml')
    with storage.private_output(path) as draft:
        draft.write(bytes(make_email(profile, to, subject, body, '8bit', host='')))
    return str(path)


def draft_sending(path):
    """The From and Reply-To addresses of a draft file ('' when it has no Reply-To), or None when it cannot be read."""
    try:
        with open(path, 'rb') as draft:
            message = email.message_from_binary_file(draft, policy=email.policy.default)
        return str(message['From'] or ''), str(message['Reply-To'] or '')
    except (OSError, TypeError, ValueError):
        return None


# Microsoft takes mail at a plus address but never sends from one, by Graph or by its SMTP servers (Exchange Online,
# Outlook.com). One rule, by the host the letter goes through: there it goes from the mailbox itself, and its
# Reply-To still names the broker's own address. Other providers send from a plus address they know ("send mail as").
MAILBOX_ONLY = ('microsoft.com', 'office365.com', 'outlook.com')


def sending_host(profile):
    """The host your letters go out through: the mail API you set up, or your SMTP server."""
    return {'graph': 'graph.microsoft.com', 'gmail': 'gmail.googleapis.com'}.get(mailsettings.load(profile).get('transport')) or smtp_host(profile)


def sending(profile, host=None):
    """The From and Reply-To ('' for none) of a letter written with `profile` (person.for_broker's result) and sent
    through `host` (by default your own sending host). Sends and the setup message use it; drafts and the send page,
    which your mail app sends from its own account, use person.sending."""
    sender, reply_to = person.sending(profile)
    mailbox = profile.get('mailbox')
    if mailbox and sender.lower() != mailbox.lower() and person.mailbox_key(sender) == person.mailbox_key(mailbox):  # a plus From
        if host is None:
            try:
                host = sending_host({**profile, 'email': mailbox})
            except errors.Oops:  # mail settings that do not fit stop the send itself, with their own message
                host = ''
        host = str(host).lower().rstrip('.')
        if any(host == d or host.endswith('.' + d) for d in MAILBOX_ONLY):
            sender = mailbox
    return sender, reply_to


def ready_message(profile, item, copy=False, host=None):
    mine = {**profile, 'email': item.get('reply_to') or item.get('sender') or profile['email'], 'sender': item.get('sender'), 'mailbox': profile['email']}
    message = make_email(mine, item['to'], item['subject'], item['body'], host=host)
    if copy and message['From'] != profile['email']:
        message['Bcc'] = profile['email']  # SMTP does not file a copy in Sent
    message['Date'] = email.utils.formatdate()
    message['Message-ID'] = email.utils.make_msgid(domain=message['From'].rsplit('@', 1)[-1])
    return message


def api_send(client, profile, items, sent):
    for number, item in enumerate(items):
        if number:
            time.sleep(2)
        message = ready_message(profile, item, host=client.host)
        client.send(message)
        sent(dict(item, message_id=message['Message-ID']))


def smtp_send(profile, items, password=None, sent=lambda item, bounced=False: None):
    """Send through your own mailbox. A password is saved only on explicit request in setup.
    The connection is encrypted and the server's identity is checked before the password is given.
    `sent` is called after each email the server accepts, so a failure half way never causes a second copy,
    and with bounced=True for one whose address the server says does not exist; the rest still go."""
    if not smtp_host(profile):
        raise errors.Oops('This tool does not know the sending server for ' + (addresses.email_domain(profile['email']) or 'your address') + '. Your provider\'s help pages list it (search its name and "SMTP server"). '
                   'Type it when "send" asks, or set FDB_SMTP_HOST to it. No server or app password? Use the send page instead; it needs nothing.')
    check_sign_in(profile)
    options = mailsettings.endpoint(profile, 'SMTP')
    host, port = options['host'], options['port']
    context, implicit = mailsettings.context(options), options['implicit']
    password = password or mailsettings.password(profile, 'SMTP', options)
    with (smtplib.SMTP_SSL(host, port, local_hostname='localhost', timeout=60, context=context) if implicit
          else smtplib.SMTP(host, port, local_hostname='localhost', timeout=60)) as server:  # your computer's name is never given; outlook.com also refuses some names
        if not implicit:
            server.starttls(context=context)
        server.login(options['user'], password)
        for number, item in enumerate(items):
            if number:
                time.sleep(2)  # no need to look like the spammers we are writing to
            message = ready_message(profile, item, copy=True, host=host)
            try:
                refused = server.send_message(message) or {}  # with a Bcc, a dead broker address no longer refuses the whole message
            except smtplib.SMTPRecipientsRefused as problem:
                refused = problem.recipients or {item['to']: None}
            if item['to'] in refused:
                if sending_limit(refused[item['to']]):
                    code, text = refused[item['to']]
                    raise SendingLimit(code, text)
                sent(item, bounced=True)
            else:
                sent(dict(item, message_id=message['Message-ID']))  # a true bounce carries this ID back; see inbound.believed_bounce


def explain(problem):
    if isinstance(problem, ssl.SSLCertVerificationError):
        return mailsettings.CERT_HELP
    if isinstance(problem, smtplib.SMTPAuthenticationError):
        return 'Your email provider refused that password. It wants an app password, not your normal one. ' + SMTP_HELP
    if limited(problem):
        said = problem.smtp_error if isinstance(problem, smtplib.SMTPResponseException) else next(iter(problem.recipients.values()))[1]
        said = ' '.join((said.decode('utf-8', 'replace') if isinstance(said, bytes) else str(said)).split())[:300]
        return ('Your email provider stopped sending: it limits how many emails you may send, and said "' + said + '". That email did not go out, '
                'and nothing after it was tried. A new account is often held to a few dozen an hour and a few hundred a day for its first week. '
                'Wait an hour, or until tomorrow if it speaks of a day, before sending more.')
    return 'That did not work: ' + str(problem)
