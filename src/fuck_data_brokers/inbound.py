"""Reading replies straight from your own mailbox, read-only, with the same app password as sending."""

import base64
import email
import email.policy
import email.utils
import hashlib
import html
import imaplib
import os
import re
import socket
import ssl
import time

from . import addresses, clock, cloudmail, errors, mailsettings, outbound, person, replies


reading_server = mailsettings.reading_server


def imap_host(profile):  # the reading server is the sending server's twin: smtp.example.com, imap.example.com
    outbound.check_sign_in(profile)
    host = mailsettings.endpoint(profile, 'IMAP')['host']
    if not host:
        raise errors.Oops('I do not know your provider\'s mail server. Set FDB_IMAP_HOST, or paste replies with "reply".')
    return host


MAILBOX_WAIT = 120  # seconds of silence from the mail server before the run gives up


def reach(connect, host, options=None):
    """The connection to your mailbox, with a limit on how long the server may stay silent. One run works at a time, so
    a server that never answers must not hold up every run after it."""
    before = socket.getdefaulttimeout()
    socket.setdefaulttimeout(MAILBOX_WAIT)  # the connection made now keeps this limit for as long as it lives
    try:
        options = options or {'port': 993, 'implicit': True}
        context = mailsettings.context(options)
        if options['implicit']:
            connect = connect or imaplib.IMAP4_SSL
            if options['port'] == 993:
                return connect(host, ssl_context=context)
            return connect(host, options['port'], ssl_context=context)
        box = (connect or imaplib.IMAP4)(host, options['port'])
        try:
            if box.starttls(ssl_context=context)[0] != 'OK':
                raise errors.Oops('The mailbox refused STARTTLS. No password was sent.')
            return box
        except BaseException:
            box.shutdown()
            raise
    finally:
        socket.setdefaulttimeout(before)


def imap_day(stamp):
    """The day before a moment, as a mail server's search wants it, such as 28-Nov-2026, whatever language the computer
    speaks. A server searches by its own date for a message, in its own timezone (RFC 3501, 6.4.4), so a bounce that came
    minutes after an evening letter can carry an earlier date than the letter's. Starting a day early misses nothing."""
    moment = time.gmtime(stamp - clock.DAY)
    return '%02d-%s-%d' % (moment.tm_mday, 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[moment.tm_mon - 1], moment.tm_year)


# Mail domains anyone can sign up at: a reply from one says nothing about which broker sent it.
SHARED_MAIL = {'gmail.com', 'googlemail.com', 'yahoo.com', 'outlook.com', 'hotmail.com', 'live.com', 'icloud.com', 'me.com', 'aol.com', 'proton.me', 'protonmail.com', 'gmx.com', 'gmx.net', 'mail.com', 'zoho.com', 'yandex.com'}
CLOSED = ('done', 'no_record', 'refused', 'bounced')
# Providers whose bounces come from a sister domain: Gmail's come from googlemail.com.
SISTER_DOMAINS = ({'gmail.com', 'googlemail.com'}, {'icloud.com', 'me.com', 'mac.com'})
DAEMONS = ('mailer-daemon', 'postmaster')


def under(domain, base):
    return bool(domain and base) and (domain == base or domain.endswith('.' + base))


def provider_domains(profile):
    """The domains your own mail provider writes from: your addresses', your sending and reading servers' (mail.example.org
    is example.org's), and their sister domains."""
    found = {addresses.email_domain(address) for address in person.own_emails(profile)}
    for host in (outbound.smtp_host(profile), mailsettings.endpoint(profile, 'IMAP')['host']):
        labels = str(host or '').strip().strip('.').lower().split('.')
        if len(labels) >= 2:
            found.add('.'.join(labels[1:] if len(labels) >= 3 else labels))
    for group in SISTER_DOMAINS:
        if found & group:
            found |= group
    return {domain for domain in found if domain}


def carries_sent_id(request, full):
    """Whether a mail quotes the ID one of the request's letters went out with."""
    return any(ident.strip('<> ').lower() in full for ident in request.get('sent_ids') or () if ident.strip('<> '))


def thread_ids(*values):
    """The message IDs a mail says it answers, from its In-Reply-To and References lines: lower case, no angle brackets."""
    return {ident.lower() for value in values for ident in re.findall(r'<([^<>\s]+)>', str(value or ''))}


def answers_letter(request, ids):
    """Whether a mail names one of the request's letters as the mail it answers. Mail programs write this on a reply by
    themselves, also when the broker forwards the letter to a colleague or a contractor at another domain. Only your
    provider, the broker's mail server and the people the broker passed the letter to ever saw that ID."""
    return bool(ids) and any(ident.strip('<> ').lower() in ids for ident in request.get('sent_ids') or ())


def thread_of(message, names=('In-Reply-To', 'References'), sep=' '):
    """Every value of the named fields (by default the thread: In-Reply-To and References) of a parsed mail, in one line.
    A mail can carry a field twice; each copy is kept, so the resolver sees all the letters the mail names (a lookup by
    name gives only the first copy)."""
    return sep.join(str(value) for name in names for value in message.get_all(name) or ())


RECIPIENTS = ('To', 'Cc', 'Delivered-To')


def plus_words(mine, recipients):
    """The plus words of your own addresses that a mail was sent to, such as "spokeo" for you+spokeo@example.com.
    `recipients` is one address list; display names and comments ("you+spokeo@example.com" <you@example.com>) are left out."""
    found = set()
    for _, address in email.utils.getaddresses([str(recipients or '').lower()]):
        local, at, domain = address.rpartition('@')
        if not at:
            continue
        if '+' in local and person.unplussed(address) in mine:
            found.add(local.split('+', 1)[1])
    return found


def answered_ref(sent, *values):
    """The request a mail answers, by the letters its In-Reply-To and References lines name. Both mail passes use this one
    rule. A thread that names the letters of two requests could be about either, so it names none: the mail is then
    judged by its subject, its sender and its text, as any other mail."""
    ids = thread_ids(*values)
    hits = [ref for ref, request in sent.items() if answers_letter(request, ids)]
    return hits[0] if len(hits) == 1 else ''


def fails_sender_checks(message):
    """Whether your mail provider found that a mail does not come from the domain it names. A provider writes what its
    checks found (SPF, DKIM, DMARC) at the top of each mail it takes in; only that top line is its own, a sender can add
    lines below it. No such line, or one that fails nothing, leaves the mail as it was read before."""
    lines = message.get_all('Authentication-Results') or []
    top = ' '.join(str(lines[0]).lower().split()) if lines else ''
    return bool(re.search(r'\bdmarc=fail\b', top) or re.search(r'\bspf=(?:fail|softfail)\b', top) and not re.search(r'\bdkim=pass\b', top))


STAMPS = {'gmail.com': 'google.com', 'googlemail.com': 'google.com'}  # the name a provider writes its checks under, when not its own


def signed_by(message, profile, home):
    """Whether your mail provider's own top Authentication-Results line says the mail is signed by the broker's domain:
    DKIM passed for it, or DMARC passed with it as the From domain. SPF alone checks only the envelope. Over IMAP the
    line counts only when it names your provider (RFC 8601 section 4.1): a server that writes none leaves the sender's
    own line on top. Gmail and Microsoft's mail APIs always write theirs, and Microsoft's names no server."""
    lines = message.get_all('Authentication-Results') or []
    top = ' '.join(str(lines[0]).lower().split()) if lines else ''
    own = provider_domains(profile)
    server = top.split(';', 1)[0].split(' ')[0]
    if mailsettings.load(profile).get('transport') not in cloudmail.PROVIDERS and not any(under(server, d) for d in own | {STAMPS[d] for d in own if d in STAMPS}):
        return False
    for part in top.split(';'):
        found = re.match(r'\s*(?:dkim|dmarc)=pass\b.*?\bheader\.(?:d|i|from)=([^\s;]+)', part)
        if found and under(found.group(1).rpartition('@')[2].rstrip('.'), home):
            return True
    return False


def believed_bounce(profile, request, broker, sender, full, forged=False):
    """Whether a bounce can be acted on. Anyone can write "mailer-daemon" in front of their own domain, so that alone
    proves nothing. It is believed when it carries the ID one of the request's letters went out with, which only your
    provider, the broker's mail server and the broker ever saw; or when it comes from your own provider's mail server,
    or from the broker's own domain. A letter sent from your mail app has no ID on record, so those two still count."""
    if carries_sent_id(request, full):
        return True
    if forged:  # the name in front of it is all the other two go by
        return False
    domain, home = addresses.plain_domain(sender), addresses.email_domain(broker.get('email'))
    if sender.split('@')[0] in DAEMONS and any(under(domain, own) for own in provider_domains(profile)):
        return True
    return home not in SHARED_MAIL and under(domain, home)


def unreadable(state, sent, seen, ref, raw, problem):
    """One message the reader cannot take apart, such as one in a character set nobody knows. It is listed once, and
    the rest are still read: one odd message, or one made to trip the reader, must not stop every run after it."""
    try:
        ident = (email.message_from_bytes(raw, policy=email.policy.default)['Message-ID'] or '').strip()
    except Exception:
        ident = ''
    ident = ident or 'sha256:' + hashlib.sha256(raw).hexdigest()
    ref = ref or next((r for r in re.findall(r'req-[0-9a-f]{8}', raw.decode('utf-8', 'replace').lower()) if r in sent), '')
    if ident in seen:
        return None
    seen.add(ident)
    if not ref:
        return None
    return {'ref': ref, 'broker': state['brokers'][sent[ref]['broker']]['name'], 'kind': 'unreadable', 'answer': None,
            'meaning': 'Mail about this request came in that I could not read to the end (' + (str(problem) or type(problem).__name__)[:120] + '), '
                       'so check it yourself: open it in your mail app, and if it answers your request, paste it with "reply".'}


def yours(profile, mine, sender):
    """Mail you sent: from one of your addresses (also with a plus word), or your own copy of a letter sent from a
    per-broker address."""
    return sender in mine or person.unplussed(sender) in mine or bool(profile.get('alias_domain')) and sender.endswith('@' + profile['alias_domain'])


def read_message(state, profile, sent, mine, seen, ref, how, raw, fallback=None):
    """What one downloaded message means for your requests: an item to list, or None for mail that is not about them."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    sender, part = addresses.sender(message['From']), message.get_body(('plain', 'html'))
    body = part.get_content() if part else ''
    stable = '\0'.join(str(v or '') for v in (message['From'], message['Date'], message['Subject'], body))
    ident = (message['Message-ID'] or '').strip() or ('sha256:' + hashlib.sha256(stable.encode('utf-8') if stable.strip('\0') else raw).hexdigest())
    full = (raw.decode('utf-8', 'replace') + ' '.join(str(piece.get_content()) for piece in message.walk() if piece.get_content_maintype() == 'text')).lower()  # decoded, so no line break splits an address
    bounce = how == 'bounce' or sender.split('@')[0] in DAEMONS or any(piece.get_content_type() == 'message/delivery-status' for piece in message.walk())
    if ref is None:  # a bounce carries a copy of the letter's headers, and so its reference, in a part of its own
        ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', full) if r in sent), '')
        if not ref and fallback:
            ref, how = fallback, 'domain'
    # A reply in the thread of a letter is about that letter, whatever its subject and wherever it comes from. A reference
    # in the subject is the sender's own choice, so it is kept when the two differ.
    answered = answered_ref(sent, thread_of(message))
    if answered and how != 'subject':
        ref = answered
    threaded = bool(ref) and ref == answered
    if ident in seen or yours(profile, mine, sender):
        return None
    seen.add(ident)  # downloaded once, read once: a bounce of other mail, or of an old address, is not fetched again
    if not ref:
        return None
    broker = state['brokers'][sent[ref]['broker']]
    # A bounce counts only if it names the address the letter goes to now, wherever it was found: a letter sent
    # again to a corrected address has not bounced. A server still trying ("Action: delayed") has not given up.
    if bounce and (broker.get('email') or '\0').lower() not in full:
        return None
    text = str(message['Subject'] or '') + '\n' + (html.unescape(re.sub(r'<[^<>]+>', ' ', body)) if part and part.get_content_subtype() == 'html' else body)[:replies.READ_LIMIT]
    actions = re.findall(r'^action:\s*([a-z]+)', full, re.M)
    if bounce and actions and 'failed' not in actions:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'delayed', 'answer': None, 'meaning': 'Your mail server has not delivered the letter yet and is still trying. Nothing changed; if it gives up, that bounce will be read.'}
    forged = fails_sender_checks(message)
    if bounce and not believed_bounce(profile, sent[ref], broker, sender, full, forged):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'This says your letter bounced, but it came from ' + (sender or 'an unknown address') + ', which is neither your own mail provider nor the broker, '
                           'and it does not carry the ID your letter went out with. Anyone can put "mailer-daemon" in front of their own domain, so I changed nothing. '
                           'If your letter really did not arrive, paste this with "reply".'}
    if how == 'domain' and ref not in full and not threaded and not (bounce and carries_sent_id(sent[ref], full)):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail came from ' + sender + ', the broker\'s own domain, but it does not name your request, so I changed nothing: it could be about something else, such as an account you hold with them. Read it yourself; if it answers your request, paste it with "reply".'}
    if forged and not bounce:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail that says it is from ' + (sender or 'an unknown address') + ' did not pass your mail provider\'s checks that it really comes from that domain, so I changed nothing. '
                           'Read it yourself; if you are sure it is theirs, paste it with "reply".'}
    reads = replies.classify(text, state.get('learned', ())) if bounce else ''
    if bounce and reads != 'bounced':
        # A bounce says one thing: the letter did not arrive. Mail dressed as one (a "mailer-daemon" name, a delivery-report
        # part) skips the checks a reply must pass, so whatever else it says (deleted, use our form, write to another
        # address) is not acted on.
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': reads, 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail from ' + (sender or 'an unknown address') + ' looks like a delivery report, but it does not plainly say your letter could not be delivered, so I changed nothing. '
                           'Read it yourself; if it answers your request, paste it with "reply".'}
    # From the broker's own domain, or, where that domain is one anyone can sign up at, from the broker's own address only.
    home = addresses.email_domain(broker.get('email'))
    theirs = sender == (broker.get('email') or '').lower() or home not in SHARED_MAIL and addresses.plain_domain(sender) == home
    if how == 'tag' and theirs and not threaded and not signed_by(message, profile, home or addresses.plain_domain(sender)):
        # The plus word is easy to guess and a From line easy to write, so a tag match needs the domain's own signature.
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail to the address you gave ' + broker['name'] + ' says it is from ' + sender + ', but your mail provider did not find it signed by that domain, so I changed nothing. '
                           'Read it yourself; if you are sure it is theirs, paste it with "reply".'}
    if bounce or threaded or addresses.plain_domain(sender) and theirs:
        return replies.read_reply(state, ref, text, proves_sent=False)  # mail from before a redraft in this run is about the old letter
    return {'ref': ref, 'broker': broker['name'], 'kind': 'stranger', 'answer': None, 'meaning': 'A reply came from ' + (sender or 'an unknown address') + ', which is not the broker\'s own address, so I changed nothing. Read it yourself; if it is theirs, paste it with "reply".'}


MISSING_FOLDERS = 'Not read, because your mailbox has no folder by this name (check FDB_IMAP_FOLDERS): '


def mail_folders():
    """The folders to read, from FDB_IMAP_FOLDERS (comma separated), INBOX when it is not set. A mail rule can file
    the brokers' replies into a folder of their own, where a look at INBOX alone never finds them."""
    return [name.strip() for name in os.environ.get('FDB_IMAP_FOLDERS', 'INBOX').split(',') if name.strip()]


def imap_folder(name):
    """The folder name in the form IMAP takes (RFC 3501, 5.1.3). Plain ASCII stays as written, "&" becomes "&-", and
    every other run of letters goes into modified UTF-7, so "Données" becomes "Donn&AOk-es". imaplib sends a name as
    ASCII and stops at an accent. A name with a space, a quote or a backslash is quoted."""
    out, run = [], []

    def close_run():
        if run:
            out.append('&' + base64.b64encode(''.join(run).encode('utf-16-be')).decode('ascii').rstrip('=').replace('/', ',') + '-')
            run.clear()

    for letter in name:
        if ' ' <= letter <= '~':
            close_run()
            out.append('&-' if letter == '&' else letter)
        else:
            run.append(letter)
    close_run()
    wire = ''.join(out)
    return '"' + wire.replace('\\', '\\\\').replace('"', '\\"') + '"' if re.search(r'[ "\\]', wire) else wire


def inbox(state, password=None, connect=None, missing=None, interactive=False):
    """Read the brokers' replies straight from your own mailbox, the way a mail app does: this computer to your
    provider, nobody in between. It only looks, it changes nothing there, and it asks only for mail about your requests:
    mail whose subject carries one of your references, bounces, whose copy of your letter carries one, and mail from the
    domain of a broker with an open request, when no other open request shares that domain, since many brokers write
    back without the reference; all of it from the day the letter went out. It asks the server once for the list and
    once for the senders and subjects, and downloads only the messages it reads. A reply is acted on only when it comes from the broker's
    own mail domain and names the request, answers in the thread of the letter (In-Reply-To, References), or is a bounce
    that names the address the letter goes to now and says the letter failed. Mail from the broker's domain that does not
    name the request, such as a receipt from a company you are also a customer of, is listed for you to read and changes
    nothing."""
    profile, out, seen = person.need_profile(state), [], set(state.get('read', []))
    mine = {address.lower() for address in person.own_emails(profile)}
    sent = {ref: r for ref, r in state['requests'].items() if r['sent_at'] and r['state'] != 'draft'}
    domains = {}
    for ref, request in sent.items():
        domain = addresses.email_domain(state['brokers'][request['broker']].get('email'))
        if domain and request['state'] not in CLOSED and domain not in SHARED_MAIL | {a.split('@')[-1] for a in mine}:
            domains.setdefault(domain, []).append(ref)

    def match_header(sender, subject, ident, arrived, thread='', recipients=''):
        sender = addresses.sender(sender)
        if (ident or '').strip() in seen or yours(profile, mine, sender):
            return None
        ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', str(subject).lower()) if r in sent), None)
        if ref:
            return ref, 'subject', None
        ref = answered_ref(sent, thread)  # a reply whose subject they changed still names the letter it answers
        if ref:
            return ref, 'thread', None
        # Sent to the address of its own that a letter asked the broker to reply to (you+spokeo@). The word is easy to
        # guess, so the reply is acted on only from the broker's own domain or with the letter's ID (read_message).
        # Only with a plus word set, and only on your first address: a plus address you used before for an account is not ours.
        # The sending word is shared by every letter, so it never names a broker; an open request goes before a closed one.
        words = plus_words({profile['email'].lower()}, recipients) if profile.get('plus_tag') else set()
        tagged = [r for r, request in sent.items() if person.broker_words(state['brokers'][request['broker']]) in words - {profile.get('plus_tag')}]
        tagged = [r for r in tagged if not arrived or arrived >= sent[r]['sent_at'] - clock.DAY]  # nothing that came first answers it
        tagged = [r for r in tagged if sent[r]['state'] not in CLOSED] or tagged
        if len(tagged) == 1:
            return tagged[0], 'tag', None
        refs = [r for r in domains.get(addresses.plain_domain(sender), []) if not arrived or arrived >= sent[r]['sent_at'] - clock.DAY]
        if sender.split('@')[0] in DAEMONS:
            return None, 'bounce', refs[0] if len(refs) == 1 else None
        if len(refs) == 1:  # sent to the address letters go from (you+privacy@), it answers a letter of that broker
            return refs[0], 'tag' if profile.get('plus_tag') and profile['plus_tag'] in words else 'domain', None

    def consume(pick, raw):
        ref, how, fallback = pick
        try:
            found = read_message(state, profile, sent, mine, seen, ref, how, raw, fallback)
        except Exception as problem:  # one odd message never stops the rest, nor every run after it
            found = unreadable(state, sent, seen, ref, raw, problem)
        if found:
            out.append(found)

    first = min((r['sent_at'] for r in sent.values()), default=0)
    settings = mailsettings.load(profile)
    try:
        if settings.get('transport') in cloudmail.PROVIDERS:
            if sent:
                client = cloudmail.connect(settings, interactive)
                for sender, subject, ident, arrived, thread, recipients, download in client.messages(first - clock.DAY):
                    pick = match_header(sender, subject, ident, arrived, thread, recipients)
                    if pick:
                        consume(pick, download())
            return out
        host = imap_host(profile)
        options = mailsettings.endpoint(profile, 'IMAP')
        password = password or mailsettings.password(profile, 'IMAP', options)
        with reach(connect, host, options) as box:
            box.login(options['user'], password)
            for folder in mail_folders():
                # A folder the server does not have answers NO and is passed over.
                if box.select(imap_folder(folder), readonly=True)[0] != 'OK':
                    if missing is not None:  # a typo in FDB_IMAP_FOLDERS would otherwise read nothing without a word
                        missing.append(folder)
                    continue
                # One search for everything since the first letter went out, and eight header lines of each; the matching is
                # done here. Two requests to the server however many letters are out, and a message read before is not
                # downloaded again. Nothing that came before a letter is an answer to it.
                status, found_ids = box.search(None, 'SINCE', imap_day(first)) if sent else ('OK', [b''])
                numbers = (found_ids[0] or b'').split() if status == 'OK' and found_ids else []
                wanted = []
                for start in range(0, len(numbers), 500):
                    for item in box.fetch(b','.join(numbers[start:start + 500]), '(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES TO CC DELIVERED-TO)])')[1]:
                        if not isinstance(item, tuple):  # a server may slip another message's flag change in
                            continue
                        try:  # header lines no parser takes are passed over, and the rest still looked at
                            head, arrived = email.message_from_bytes(item[1], policy=email.policy.default), imaplib.Internaldate2tuple(item[0])
                            pick = match_header(head['From'], head['Subject'], head['Message-ID'], time.mktime(arrived) if arrived else None, thread_of(head), thread_of(head, RECIPIENTS, ', '))
                        except Exception:
                            continue
                        if pick:
                            wanted.append((pick, item[0].split()[0]))
                for pick, number in wanted:
                    raw = next((item[1] for item in box.fetch(number, '(BODY.PEEK[])')[1] if isinstance(item, tuple)), None)
                    if raw is not None:
                        consume(pick, raw)
    except ssl.SSLCertVerificationError:
        raise errors.Oops(mailsettings.CERT_HELP) from None
    except imaplib.IMAP4.error as problem:
        raise errors.Oops('Your mailbox said no (' + str(problem)[:120] + '). It wants an app password, and mail-app access (IMAP) switched on in your email settings.')
    finally:  # mail already acted on stays recorded when a run stops partway; read again, a refusal would count twice
        state['read'] = sorted(seen)
    return out
