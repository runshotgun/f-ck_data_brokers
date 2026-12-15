"""What a broker's web form would take from you, read before you fill it in. Fills in nothing."""

import base64
import html
import html.parser
import http.client
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from . import VERSION, addresses, clock, errors, person, records


# Companies that run privacy request forms for many brokers. A link in a broker's reply is kept, and a form page is
# read, only when it is on the broker's own domain or on one of these. Anything else (a click tracker, a link
# shortener, a stranger's site) is left alone.
FORM_HOSTS = ('onetrust.com', 'dporganizer.com', 'datagrail.io', 'ketch.com', 'transcend.io', 'securiti.ai', 'truyo.com', 'osano.com', 'trustarc.com')
GOOGLE_FORMS = re.compile(r'https://docs\.google\.com/forms/', re.IGNORECASE)
GOOGLE_FORM_ID = re.compile(r'https://docs\.google\.com/forms/d/(?:e/)?([A-Za-z0-9_-]{10,})', re.IGNORECASE)

# What a field asks for, read from its label. The first match wins, so "Email address" is an email, not an address.
ASKS = [
    ('identity document', r'\b(?:government|passport|driver.?s?.licen[cs]e|national.?id|identity (?:document|card|number)|photo id|id (?:card|document|file)|social security|ssn|uniqueid|sin|in?dentification)\b|nationalid'),
    ('photo of you', r'\b(?:photo|photograph|selfie|picture|image of your face)\b'),
    ('date of birth', r'\b(?:(?:date|year) of birth|birth ?(?:date|year)|birthday|dob)\b|dateofbirth'),
    ('email', r'e-?mail'),
    ('phone number', r'\b(?:phone|telephone|mobile|cell)\b|phonenumber'),
    ('postal code', r'\b(?:zip|postal(?! address)|post ?code)\b'),
    ('street address', r'\b(?:address|street)\b'),
    ('name', r'\bname\b|firstname|lastname'),
    ('city', r'\b(?:city|town|locality)\b'),
    ('region', r'\b(?:(?<!please )state(?! (?:the|what|which|why|your|any))|province|region|territor(?:y|ies)|county)\b'),  # "please state what..." is a verb
    ('country', r'\bcountry\b'),
]
# What every letter already gives a broker. A form asking for anything else is asking for more than it needs to find you.
LETTER_GIVES = {'name', 'email', 'city', 'region', 'country'}
FORM_CHOICES = ('Multiselect', 'Select', 'TextBlock')


def asks_for(label, kind=''):
    """What a question wants from you. A list to pick from only counts when it asks where you live, or for a document or photo."""
    text = ' '.join(str(label).lower().split())
    what = next((what for what, pattern in ASKS if re.search(pattern, text)), '')
    if kind == 'File':
        return what if what in ('identity document', 'photo of you') else 'file upload'
    return what if kind not in FORM_CHOICES or what in ('identity document', 'photo of you', 'region', 'country') else ''


def registered_domain(host):
    parts = str(host).lower().strip('.').split('.')
    return '.'.join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ('co', 'com', 'org', 'net', 'gov', 'ac') else parts[-2:])


def google_form(url):
    """Which Google Form a link opens, or nothing."""
    found = GOOGLE_FORM_ID.match(str(url or '').strip())
    return found.group(1) if found else ''


def their_domains(broker):
    """The broker's own domains: its mail domain and the sites in its record. A Google Form in its record does not make
    all of google.com theirs."""
    sites = [addresses.web_address(broker.get(k)) for k in ('website', 'rights_url')]
    return ({registered_domain(addresses.email_domain(broker.get('email')))} | {registered_domain(urllib.parse.urlsplit(site).hostname or '') for site in sites if not GOOGLE_FORMS.match(site)}) - {''}


def form_host_allowed(url, broker, vouched=''):
    """A form page we may read: https, and on the broker's own domain or a known privacy form service. Anyone can make
    a Google Form, so one counts only when it is the very form the broker's record names, or the one `vouched` for:
    where their own site sent us, or a form the person gave us to read themselves."""
    parsed = urllib.parse.urlsplit(str(url))
    host = (parsed.hostname or '').lower()
    # A browser reads "\" as "/", and what stands before "@" as a sign-in name: https://elsewhere.example\@broker.example/
    # opens elsewhere.example while its host reads as the broker's. Neither belongs in a form's address.
    if parsed.scheme != 'https' or not host or '\\' in str(url) or '@' in parsed.netloc or re.search(r'[\x00-\x20\x7f]', str(url)):
        return False
    if GOOGLE_FORMS.match(url):
        return bool(google_form(url)) and google_form(url) in {google_form(broker.get(k)) for k in ('rights_url', 'website')} | {google_form(vouched)}
    return registered_domain(host) in their_domains(broker) or any(host == h or host.endswith('.' + h) for h in FORM_HOSTS)


# A link in a reply, read up to a space or a bracket. JavaScript's encodeURIComponent leaves an apostrophe in
# o'connor%40example.com, so the address check reads all of it; the link kept ends at the quote that opened it.
LINK = re.compile(r'https://[^\s"<>\])]+')


def links(text):
    """Each link in a text: where it starts, the link itself, and all the text it could carry your address in."""
    found = []
    for match in LINK.finditer(text):
        whole = match.group(0)
        url = whole.split("'", 1)[0] if text[match.start() - 1:match.start()] == "'" else whole
        found.append((match.start(), url.rstrip('.,;:!?\''), whole))
    return found


def strangers_forms(text, broker):
    """Google Forms a reply links to that are not the broker's own, as far as anyone can tell: set aside, and named."""
    found = (url for _, url, _ in links(html.unescape(str(text))))
    return sorted({url for url in found if GOOGLE_FORMS.match(url) and not form_host_allowed(url, broker)})


# An address in a decoded link: the separators of a URL and its query end it, so two values never read as one address.
# An apostrophe stays inside (o'connor@); a quote around an address is cut off where the address is compared.
LINK_ADDRESS = re.compile(r'[^\s@&=?#/;,:<>"()\[\]]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+')


def form_link(text, broker, profile, ref=''):
    """The form a reply sends you to, if it names one we may read. A link carrying your email address or the request's
    reference was made for you alone, so it is never kept: following it would tell them you read their mail."""
    text = html.unescape(str(text))
    # Each address of yours counts in any plus form: the From (you+privacy@), a plus word you used before, and the bare
    # mailbox that Microsoft sends from ('mailbox'). A broker can build the link from any address one of its letters showed.
    # Each address in the link is compared as a mailbox key (person.mailbox_key), so the plus part and Gmail's dots do not matter.
    exact = {v.strip().lower() for v in ','.join(filter(None, (profile.get(k) for k in ('email', 'email2', 'sender', 'mailbox')))).split(',') if '@' in v}
    mine = {person.mailbox_key(v) for v in exact}  # exact addresses are also found as plain text, as upstream did
    best, score = '', -1
    for start, url, whole in links(text):
        levels = [urllib.parse.unquote(whole)]
        while len(levels) < 5 and urllib.parse.unquote(levels[-1]) != levels[-1]:  # a return link inside the link is encoded once more
            levels.append(urllib.parse.unquote(levels[-1]))
        plain = '\n'.join(levels).lower()  # each level is checked: a later decode can change the address itself
        if not form_host_allowed(url, broker) or any(v in plain for v in exact) or any(person.mailbox_key(a.strip("'")) in mine for a in LINK_ADDRESS.findall(plain)) or (ref and ref.lower() in plain):
            continue
        before = text[max(0, start - 120):start].lower()
        points = 3 * bool(re.search(r'delet|eras', before)) + bool(re.search(r'form|portal|request|privacy', before + url.lower())) - bool(re.search(r'opt.?out|unsubscribe', before))
        if points > score:
            best, score = url, points
    return best


# Some special-purpose ranges count as global on older Pythons. None is needed for a website.
SPECIAL = tuple(map(ipaddress.ip_network, ('192.0.0.0/24', '192.88.99.0/24', '2001::/23', '2002::/16', '3fff::/20')))
UNICAST_V6 = ipaddress.ip_network('2000::/3')
NAT64 = ipaddress.ip_network('64:ff9b::/96')


def public_web_address(ip):
    """For mapped addresses and the standard NAT64 prefix, check the IPv4 destination too."""
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in NAT64:
            ip = ipaddress.IPv4Address(ip.packed[-4:])
        elif ip not in UNICAST_V6:
            return False
    return ip.is_global and not ip.is_multicast and not any(ip in block for block in SPECIAL)


def public_addresses(host, port):
    """Use a form host only if every address it returns is on the public internet."""
    found = []
    for _, _, _, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        # An IPv6 scope can be in the address itself or in the fourth field of the socket address.
        if '%' in address[0] or (len(address) == 4 and address[3]) or not public_web_address(ipaddress.ip_address(address[0])):
            raise OSError(host + ' points to this computer, your own network or another address that is not a public website.')
        found.append(address[0])
    if not found:
        raise OSError('No address for ' + host)
    return found


class PublicOnly(http.client.HTTPSConnection):
    """A connection made only to an address that was just checked, so a name cannot give one answer to the check
    and another to the connection."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = self.connect_public

    def connect_public(self, address, *rest):
        if self._tunnel_host:
            # The proxy would look up the name again. Never let it choose another address or bypass it.
            raise OSError('Cannot verify the website address through an HTTPS proxy.')
        problem = OSError('No address for ' + str(address[0]))
        for ip in public_addresses(*address):
            try:
                return socket.create_connection((ip, address[1]), *rest)
            except OSError as failed:
                problem = failed
        raise problem


class PublicHTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(PublicOnly, req, context=self._context)


class StayOnTheirSite(urllib.request.HTTPRedirectHandler):
    """Every hop of a redirect is checked before it is asked for, not only the page it ends on."""

    def __init__(self, broker):
        self.broker = broker

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        sent_by_them = registered_domain(urllib.parse.urlsplit(req.full_url).hostname or '') in their_domains(self.broker)  # their own site vouches for a Google Form
        if not form_host_allowed(newurl, self.broker, newurl if sent_by_them else ''):  # refused before it is asked for: no request ever reaches it
            where = urllib.parse.urlsplit(newurl)
            raise errors.Oops('Their page sent me on to ' + where.scheme + '://' + (where.hostname or '') + ', which is not ' + self.broker['name'] + '\'s own https site or a privacy form service, so I stopped.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_page(url, broker, vouched=''):
    """Fetch one form page, the way a browser asks for it, but with no cookies and nothing about you. A redirect is
    followed only while every hop stays on the broker's domain or the form services."""
    if not form_host_allowed(url, broker, vouched):
        raise errors.Oops('That page is not on ' + broker['name'] + '\'s own website or a privacy form service, so it is not read.')
    asked = urllib.request.Request(url, headers={'User-Agent': 'fuck_data_brokers/' + VERSION + ' (reads what a privacy form asks for)', 'Accept': 'text/html,*/*'})
    with urllib.request.build_opener(StayOnTheirSite(broker), PublicHTTPS).open(asked, timeout=30) as response:  # nosec B310
        return response.read(8 * 1024 * 1024).decode('utf-8', 'replace')


def onetrust_fields(page):
    """OneTrust forms carry their whole setup in the page: every question, whether it is required, the rules that show
    it, and the checks after you submit."""
    found = re.search(r'<script id="dsar-components-state" type="application/json">(.*?)</script>', page, re.DOTALL)
    if not found:
        return None
    raw = found.group(1)
    for coded, plain in (('&q;', '"'), ('&s;', "'"), ('&l;', '<'), ('&g;', '>'), ('&a;', '&')):
        raw = raw.replace(coded, plain)
    body = next((v.get('body') for k, v in json.loads(raw).items() if '/webform/' in k and isinstance(v, dict)), None)
    if not isinstance(body, dict):
        return None
    words = next((body.get('formTranslations', {}).get(code) for code in ('en-us', 'en') if body.get('formTranslations', {}).get(code)), {})
    deletion = {t['fieldName'] for t in body.get('requestTypes', []) if t.get('isSelected') and re.search(r'delet|eras', str(words.get(t['fieldName'], '')), re.IGNORECASE)}
    fields = []
    for field in body.get('formFields', []):
        if not field.get('isSelected') or field.get('isHidden') or field.get('inputType') == 'TextBlock':
            continue
        required = 'yes' if field.get('isRequired') else 'no'
        if required == 'yes' and field.get('hasVisibilityRule'):
            rules = (field.get('visibilityRules') or {}).get('rules') or []
            conditions = [c for rule in rules for c in rule.get('ruleConditions', [])]
            if rules and all(c.get('selectedField') == 'requestTypes' for c in conditions) and all(a.get('action') == 'SHOW_QUESTION' for rule in rules for a in rule.get('actions', [])):
                if not any(s.get('valueToCompareWith') in deletion for c in conditions for s in c.get('ruleSubConditions', [])):
                    continue  # shown only for other kinds of request, never for a deletion
            else:
                required = 'sometimes'
        fields.append({'label': addresses.printable(words.get(field.get('fieldKey')) or field.get('fieldKey'))[:120], 'type': field.get('inputType', ''), 'required': required})
    checks = body.get('idVerification') or {}
    if any(s.get('fieldName') == 'AttachmentSubmission' and s.get('value') for s in body.get('formSettingInputs', [])):
        fields.append({'label': 'Attach a file', 'type': 'File', 'required': 'no'})
    return {'made_with': 'OneTrust', 'fields': fields, 'email_check': bool(checks.get('EmailVerification')), 'phone_check': bool(checks.get('EnablePhoneNumberVerification')),
            'id_check': bool(checks.get('IdVerificationEnabled')) and 'NoVerificationApplied' not in (checks.get('DefaultIdVerification') or [])}


def google_form_fields(page):
    """A Google Form lists its questions in the page. Questions after the first section may be skipped, depending on
    the answers, so there they count as asked only sometimes."""
    found = re.search(r'FB_PUBLIC_LOAD_DATA_\s*=\s*(\[.*?\]);\s*</script>', page, re.DOTALL)
    if not found:
        return None
    fields, section = [], 0
    for item in json.loads(found.group(1))[1][1] or []:
        if item[3] == 8:
            section += 1
        if item[3] in (6, 8, 11, 12) or len(item) < 5 or not item[4]:
            continue
        required = bool(item[4][0][2]) if len(item[4][0]) > 2 else False
        fields.append({'label': ' '.join(addresses.printable(item[1] or '').split())[:120], 'type': 'File' if item[3] == 13 else 'Select' if item[3] in (2, 3, 4, 5, 7) else 'Text',
                       'required': ('sometimes' if section else 'yes') if required else 'no'})
    return {'made_with': 'Google Forms', 'fields': fields, 'email_check': False, 'phone_check': False, 'id_check': False}


class FormReader(html.parser.HTMLParser):
    """The questions of a plain web form: each input, box and list, its label, and whether it must be filled."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.labels, self.controls, self.label, self.waiting, self.form, self.musts, self.searches = {}, [], None, '', 0, {}, set()

    def handle_starttag(self, tag, attrs):
        a = {k: v or '' for k, v in attrs}
        kind = a.get('type', '').lower()
        if tag == 'form':
            self.form, self.waiting = self.form + 1, ''
            if re.search(r'(?<![a-z])search', ' '.join(a.get(k, '') for k in ('action', 'role', 'id', 'class')), re.IGNORECASE):  # not "research"
                self.searches.add(self.form)
        elif tag == 'label':
            self.label = {'for': a.get('for', ''), 'text': [], 'controls': []}
        elif tag == 'span' and 'required' in a.get('class', '').lower().split() and self.label is not None:
            self.label['text'].append('*')
        elif tag == 'input' and kind == 'hidden' and a.get('name', '').lower() == 'required':
            # Mail-a-form scripts list the fields that must be filled in a hidden box.
            self.musts.setdefault(self.form, set()).update(n.strip().lower() for n in a.get('value', '').split(',') if n.strip())
        elif tag in ('input', 'select', 'textarea') and kind not in ('hidden', 'submit', 'button', 'reset', 'image', 'search'):
            control = {**a, 'tag': tag, 'form': self.form, 'label': ''}
            if self.label is not None:
                self.label['controls'].append(control)
            elif kind not in ('radio', 'checkbox'):
                control['label'] = self.waiting  # <label>Name</label><input>: the label just before it, if any
            self.waiting = ''
            self.controls.append(control)

    def handle_data(self, data):
        if self.label is not None:
            self.label['text'].append(data)

    def handle_endtag(self, tag):
        if tag == 'label' and self.label is not None:
            text = ' '.join(''.join(self.label['text']).split())
            if self.label['for']:
                self.labels[self.label['for']] = text
            elif self.label['controls']:
                for control in self.label['controls']:
                    control['label'] = text
            else:
                self.waiting = text
            self.label = None


def field_name(name):
    """A field's name as the site knows it; some hide it in base64 to put off robots."""
    try:
        plain = base64.b64decode(name, validate=True).decode('ascii')
    except (ValueError, UnicodeDecodeError):
        return name
    return plain if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', plain) else name


def html_form_fields(page):
    reader = FormReader()
    reader.feed(page)
    forms = {}
    for control in reader.controls:
        if control.get('type', '').lower() in ('radio', 'checkbox') or control['form'] in reader.searches:
            continue
        label = reader.labels.get(control.get('id', '')) or control['label'] or control.get('aria-label') or control.get('placeholder') or ''
        forms.setdefault(control['form'], []).append((label, control))
    for number, controls in list(forms.items()):
        labels = [label for label, _ in controls if label]
        if labels and all(re.search(r'\bsearch\b|what can we help you find', label, re.IGNORECASE) for label in labels):
            del forms[number]  # the site's search box is not a privacy form
    if not forms:
        return None
    # The privacy form is the one with the most labelled questions, not the site's search box.
    number, controls = max(forms.items(), key=lambda item: (sum(1 for label, _ in item[1] if label), len(item[1])))
    labelled = any(label for label, _ in controls)
    musts, fields, seen = reader.musts.get(number, set()), [], set()
    for label, control in controls:
        marked = 'required' in control or 'required' in control.get('class', '').lower().split() or control.get('aria-required') == 'true' or field_name(control.get('name', '')).lower() in musts
        if labelled and not label and not marked:
            continue  # a box nobody can see the question for, and nobody must fill, is a trap for robots
        label = label or control.get('name', '')
        name = control.get('name') or label
        if not label or name in seen:
            continue
        seen.add(name)
        required = marked or '*' in label or '(required)' in label.lower()
        fields.append({'label': addresses.printable(re.sub(r'\(required\)', '', label, flags=re.IGNORECASE).replace('*', '')).strip()[:120], 'type': 'File' if control.get('type', '').lower() == 'file' else 'Text', 'required': 'yes' if required else 'no'})
    return {'made_with': 'a plain web form', 'fields': fields, 'email_check': False, 'phone_check': False, 'id_check': False} if fields else None


def check_form(url, broker, read=None):
    """Read their form and say what it would take from you, compared with what your letter already gave them.
    Nothing is filled in or sent; the page is only read."""
    page = (read or read_page)(url, broker)
    try:
        form = onetrust_fields(page) or google_form_fields(page) or html_form_fields(page)
    except (LookupError, TypeError, AttributeError, ValueError, RecursionError):  # a page shaped unlike any we know is unknown, not a crash
        form = None
    if not form:
        return {'url': url, 'made_with': 'unknown', 'fields': [], 'needs': [], 'may_need': [], 'optional': [], 'checked': clock.day(clock.now()),
                'meaning': 'Their form is built by scripts as it opens, so its questions cannot be read from here. Open it and look before you type anything.'}
    for field in form['fields']:
        field['asks'] = asks_for(field['label'], field['type'])
        if field['required'] == 'yes' and re.search(r'\bagent\b|authori[sz]|on (?:someone|somebody)(?: else)?.s behalf|behalf of', field['label'], re.IGNORECASE):
            field['required'] = 'sometimes'  # asked of someone acting for you, not of you
    beyond = lambda level: sorted({f['asks'] for f in form['fields'] if f['required'] == level and f['asks'] and f['asks'] not in LETTER_GIVES})
    needs, may_need = beyond('yes'), [a for a in beyond('sometimes') if a not in beyond('yes')]
    optional = [a for a in beyond('no') if a not in needs + may_need]
    if form['id_check']:
        needs = sorted(set(needs) | {'identity document'})
    words = ['Made with ' + form['made_with'] + '.']
    if needs:
        words.append('It insists on: ' + ', '.join(needs) + '.')
        if 'identity document' in needs or 'photo of you' in needs:
            words.append('Close the form and run "noid" with its reference.')
    else:
        words.append('It needs nothing your letter did not already give them.')
    if may_need:
        words.append('Depending on your answers it may also ask for: ' + ', '.join(may_need) + '.')
    if optional:
        words.append('Leave these empty, they are optional: ' + ', '.join(optional) + '.')
    words += ['It sends a link to your email to confirm.'] * form['email_check'] + ['It wants to confirm your phone number.'] * form['phone_check']
    return {'url': url, 'made_with': form['made_with'], 'fields': form['fields'], 'needs': needs, 'may_need': may_need, 'optional': optional,
            'email_check': form['email_check'], 'phone_check': form['phone_check'], 'checked': clock.day(clock.now()), 'meaning': ' '.join(words)}


def request_form(state, request):
    """The form for this request: the one their reply named, or their privacy page."""
    return request.get('form_url') or addresses.form_url(state['brokers'][request['broker']])


def form_check(state, ref, url=''):
    """Read the form for a request (or another page of the same broker's that you give) and keep what it asks for with the request."""
    request = state['requests'].get(str(ref or '').strip())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    broker = state['brokers'][request['broker']]
    given = str(url or '').strip()  # a Google Form the person gives is read for them; reading it does not make it the broker's
    url = given or request_form(state, request)
    if not url:
        raise errors.Oops(broker['name'] + ' has no form page on record. Give its address.')
    try:
        found = check_form(url, broker, read=lambda page, whose: read_page(page, whose, given))
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as problem:
        raise errors.Oops('Their form could not be read: ' + (str(getattr(problem, 'reason', '') or problem) or type(problem).__name__)[:160]
                          + '. If it also fails for you, run "formproblem ' + request['ref'] + ' broken".') from None
    if found['needs'] and not {'identity document', 'photo of you'}.intersection(found['needs']):
        found['meaning'] += ' To decline the extra details, run "formproblem ' + request['ref'] + ' details".'
    if GOOGLE_FORMS.match(url) and not form_host_allowed(url, broker):
        found['meaning'] = ('This Google Form is not the one in ' + broker['name'] + '\'s record, and anyone can make one: fill it in only if you know it is theirs. ') + found['meaning']
    request['form_check'] = {k: found[k] for k in ('url', 'made_with', 'needs', 'may_need', 'optional', 'checked', 'meaning')}
    records.log(request, 'Form read: ' + (', '.join(found['needs']) or 'nothing') + ' beyond what the letter gave.')
    return {'ref': request['ref'], 'broker': broker['name'], **found}
