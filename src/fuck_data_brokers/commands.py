"""What each menu item and command does when a person runs it."""

import hashlib
import http.client
import json
import os
import re
import smtplib
import sys
import urllib.request
from pathlib import Path

from . import VERSION, addresses, cloudmail, errors, formcheck, inbound, laws, mailsettings, outbound, pages, person, prompts, records, registry, replies, roster, storage, tracker


def pick_place(default):
    keys = list(laws.PLACES)
    print('Which location should the tool use for your request? Choose Anywhere else for a general privacy-policy request.')
    for number, key in enumerate(keys, 1):
        label, law = laws.PLACES[key]
        print('   ' + str(number) + '. ' + label + (' (privacy policy)' if laws.applicable(law) == 'policy' and key != 'other' else ''))
    while True:
        answer = prompts.ask('Pick a number', str(keys.index(default) + 1 if default in keys else len(keys))).lower()
        if answer in ('/back', '/forward'):
            return answer
        number = prompts.menu_number(answer, len(keys))
        if number:
            return keys[number - 1]
        for key in keys:
            if answer in (key, laws.PLACES[key][0].lower()):
                return key
        print('Pick one number from the list. If you move around, pick where you live most of the year. Not sure? Pick ' + str(len(keys)) + '.')


def region_prompt(country):
    country = ' '.join(country.casefold().replace('.', '').split())
    if country in ('uk', 'gb', 'gbr', 'united kingdom', 'great britain', 'england',
                   'scotland', 'wales', 'northern ireland',
                   'united kingdom of great britain and northern ireland'):
        return 'County or local area'
    if country in ('us', 'usa', 'united states', 'united states of america', 'au', 'aus', 'australia'):
        return 'State or territory'
    if country in ('ca', 'can', 'canada'):
        return 'Province or territory'
    if country in ('jp', 'jpn', 'japan', '日本'):
        return 'Prefecture'
    return 'County, province, state or other region'


def do_setup(state, mail=None, remember=False):
    if remember and mail in (None, 'clear'):
        raise errors.Oops('Use --remember with setup --mail and a provider.')
    configure = cloudmail.configure if mail in cloudmail.PROVIDERS else mailsettings.configure
    if mail and (state.get('profile') or mail == 'clear'):
        return configure(state.get('profile'), mail, remember)
    old = dict(state.get('profile') or {})
    print('\nWhose details should the brokers remove? Your answers are saved on this computer.')
    print('When you send a request, the broker receives the details in that letter.')
    print('Enter to continue | Ctrl+Q to quit')
    print('Location details are optional. Leave them blank if they do not apply, or type - to clear a saved value.')
    fields = [('name', 'Your full legal name'), ('other_names', 'Other names brokers may know you by, such as one without accents, separated by commas (optional; - to clear)'),
              ('email', 'Your email address (brokers reply here)'),
              ('email2', 'Other emails brokers may have, separated by commas (optional; - to clear)'),
              ('reply_only', 'Is your first address new, made only for these requests? Then letters give brokers only the other one (y/n)'),
              ('alias_domain', 'Your own catch-all domain, to give each broker its own address (optional; - to clear)'),
              ('country', 'Country or territory (optional)'), ('city', 'Town, city, village or other locality (optional)'),
              ('region', ''), ('place', '')]
    index, back = 0, False
    while True:
        field, label = fields[index]
        if field == 'reply_only' and not old.get('email2', '').strip():
            old['reply_only'] = False  # only one address: brokers are given it whatever it is
            index += -1 if back else 1
            continue
        back = False
        if index == 1:
            print('/back for the previous field | /forward to keep an answer')
        if field == 'region':
            label = region_prompt(old.get('country', '')) + ' (optional)'
        default = ('y' if old.get(field) is True else 'n') if field == 'reply_only' else old.get(field, '')
        answer = pick_place(default) if field == 'place' else prompts.ask(label, default)
        if answer.lower() == '/back':
            if index == 0:
                print('This is the first field.')
            index, back = max(0, index - 1), True
            continue
        if answer.lower() == '/forward':
            if field not in old:
                print('Answer this field first, or press Enter to leave an optional field blank.')
                continue
        elif field == 'reply_only':
            # Kept as a real yes or no, so a "n" kept with Enter when setup asks again stays no.
            if answer.strip().lower() not in ('y', 'yes', 'n', 'no'):
                print('Answer y or n.')
                continue
            old[field] = answer.strip().lower() in ('y', 'yes')
        else:
            old[field] = '' if field in ('city', 'region', 'country', 'email2', 'alias_domain', 'other_names') and answer == '-' else answer
        index += 1
        if index < len(fields):
            continue
        index = 0
        try:
            person.set_profile(state, old['name'], old['email'], old['city'], old['region'], old['country'], old['place'], '' if old['email2'].strip() == '-' else old['email2'],
                               old.get('reply_only') is True, old.get('alias_domain', ''), old.get('other_names', ''), old.get('plus_tag', ''))
            break
        except errors.Oops as problem:
            print('\n' + str(problem) + ' Try again; press Enter to keep an answer.\n')
    saved, known = state['profile'], person.lookup_emails(state['profile'])
    print('Saved. No street address, no birthday, no ID. They get the minimum.'
          + ('\nEach broker is written from an address of its own at ' + saved['alias_domain'] + ', which it is asked not to add to your records. Letters give brokers '
             + ', '.join(known) + ' to find you by.' if saved.get('alias_domain')
             else '\nLetters give brokers only ' + ', '.join(known) + ' to find you by, and are sent from ' + saved['email'] + ', which they are asked not to add to your records.' if saved.get('reply_only')
             else ('\nLetters will list both email addresses so brokers can find either one.' if len(known) == 2 else '\nLetters will list all ' + str(len(known)) + ' email addresses so brokers can find any of them.') * ('email2' in saved)))
    rewritten = tracker.redraft(state)
    if rewritten:
        print(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet now carry these details.')
    if old['place'] == 'california':
        print('\n' + person.DROP_TIP)
    if mail:
        configure(saved, mail, remember)


def do_plus(state, word):
    """setup --plus WORD: letters go from you+WORD@ and each broker is asked to reply to you+broker@; "-" switches it off.
    A flag, not a setup question, so the rest of the profile stays as it is."""
    old = person.need_profile(state)
    keep = {key: old.get(key, '') for key in ('name', 'email', 'city', 'region', 'country', 'place', 'email2', 'alias_domain', 'other_names')}
    saved = person.set_profile(state, reply_only=old.get('reply_only') is True, plus_tag='' if word.strip() == '-' else word, **keep)
    sender, reply_to = outbound.sending(person.for_broker(saved, {'name': 'Spokeo'}))
    print(('Letters go from ' + sender + '. Add it to your mail provider as a "send mail as" address, or the provider may send from your plain address.'
           if sender != saved['email'] else 'Your mail provider sends only from your own address, so letters go from ' + sender + '.') +
          (' Each broker is asked to reply to an address of its own, such as ' + reply_to + '.' if reply_to else '') if saved.get('plus_tag') else 'Plus addressing is off. Letters go from ' + saved['email'] + '.')
    rewritten = tracker.redraft(state)
    if rewritten:
        print(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet now carry these details.')


def do_import(state):
    print('\nLoading brokers and platforms from public registries and reviewed sources...')
    result = roster.load_brokers(state)
    print('Loaded {in_registry:,} entries from {from}.'.format(**result))
    print('New to your list: {new:,} | With an email address: {with_email:,} | Removed: {dropped:,}'.format(**result))
    print(registry.REGISTRY_CREDIT)


BROKER_REGIONS = {
    'Africa': {'south_africa'},
    'Asia': {'india', 'israel', 'japan', 'turkey', 'south_korea', 'singapore', 'hong_kong', 'taiwan'},  # Türkiye with Israel under Western Asia, as the UN M49 regions place them
    'Europe': {'eu', 'uk', 'switzerland', 'albania', 'bosnia_herzegovina', 'kosovo', 'montenegro', 'north_macedonia', 'serbia', 'ukraine', 'moldova'},
    'North America': {*laws.US_PLACES, 'quebec', 'canada_other', 'mexico', 'costa_rica', 'el_salvador', 'nicaragua', 'panama', 'dominican_republic', 'jamaica', 'barbados', 'bahamas',
                      'belize', 'guatemala', 'honduras', 'trinidad_tobago'},
    'Oceania': {'australia', 'new_zealand'},
    'South America': {'argentina', 'brazil', 'chile', 'colombia', 'ecuador', 'peru', 'uruguay', 'guyana', 'suriname', 'paraguay'},
}


def browse_brokers(state):
    options = list(BROKER_REGIONS) + ['Region unspecified', 'All brokers']
    print('\nChoose a region')
    for number, label in enumerate(options, 1):
        print('  {}. {}'.format(number, label))
    print('  0. Back to menu')
    while True:
        answer = prompts.ask('Region').strip().lower()
        if answer in ('0', 'b', 'back'):
            return
        number = int(answer) if len(answer) == 1 and answer.isdecimal() else 0
        if 1 <= number <= len(options):
            break
        print('Choose a region number, or 0 to go back.')

    label = options[number - 1]
    roster.load_brokers(state)
    known_places = set().union(*BROKER_REGIONS.values())
    matches = []
    for key, broker in state['brokers'].items():
        if key.startswith('app-') or broker.get('same_as'):
            continue
        places = set(broker.get('only') or ())
        if (label == 'All brokers' or places.intersection(BROKER_REGIONS.get(label, ()))
                or (label == 'Region unspecified' and not places.intersection(known_places))):
            matches.append(broker)
    print('\n{} ({} brokers)'.format(label, len(matches)))
    for number, broker in enumerate(sorted(matches, key=lambda b: b['name'].casefold()), 1):
        contact = broker.get('email') or addresses.form_url(broker)
        print('  {}. {}{}'.format(number, broker['name'], ' | ' + contact if contact else ''))
    if label in BROKER_REGIONS:
        print('Based on recorded coverage. Brokers without a known region are under Region unspecified.')


def forms_hint(state):
    count = sum(records.form_waiting(r) for r in state['requests'].values())
    if count:
        print('Forms waiting for you: ' + str(count) + '. Run "forms --limit 0" to see them. After submitting each one, run "sent REF" with its reference.')


def do_letters(state, limit=20, match=None, everything=False):
    if person.need_profile(state) and not state['brokers']:  # no list yet (the region menu can be left without one): get it now
        print('\nGetting the list of data brokers first...')
        roster.load_brokers(state)
    if match is None:
        match = prompts.ask('\nWrite to every broker, or only names containing a word? (Enter for every broker)')
    made = tracker.prepare(state, limit, match, everything=everything)
    if everything and made:
        print('\nYou asked for everything. A platform that gets one of these letters is asked to close your account and delete all of it. Download your data first: run "apps".')
    if not made:
        scope = ' for this filter' if match else ''
        print('\nNo new letters to write' + scope + '. Run "list" to see existing requests or "forms" for brokers without email.')
        forms_hint(state)
        want = str(match or '').strip().lower()
        if want and roster.apps_avoided(state):
            skipped_apps = [b['name'] for k, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower())
                            if roster.is_app(k) and not b.get('same_as') and b.get('email') and want in b['name'].lower()]
            if skipped_apps:
                print('Skipped app-* platform' + 's' * (len(skipped_apps) != 1) + ' (app-* platforms are turned off; run "apps on" to allow named ones): '
                      + ', '.join(skipped_apps[:5]) + (' ... and ' + str(len(skipped_apps) - 5) + ' more' if len(skipped_apps) > 5 else '') + '.')
        return
    if state['profile'].get('reply_only'):
        print('\nEach letter lists your name, lookup addresses and any location details you supplied.')
    else:
        print('\nEach letter includes your name and email address, plus any second email, locality, region and country or territory you supplied.')
    print('\nWrote ' + str(len(made)) + ' letters. Drafts are in ' + str(storage.home() / 'outbox') + '\n')
    for request in made[:5]:
        broker = state['brokers'][request['broker']]
        print('  ' + request['ref'] + '  ' + broker['name'] + '  <' + broker['email'] + '>')
    if len(made) > 5:
        print('  ... and ' + str(len(made) - 5) + ' more.')
    if state.get('simplelogin'):
        print('\nReview the letters here, then run "send" to use SimpleLogin. Opening a draft manually bypasses your alias.\n  ' + pages.write_send_page(state))
        return
    settings = mailsettings.load()
    if settings:
        print('\nReview the letters here, then run "send" with your saved mail settings.\n  ' + pages.write_send_page(state))
        return
    print('\nSending costs nothing. Use the free mailbox you already have. Two ways:')
    print('  1. Open this page and click one button per letter, then run "sent all" (in the menu: "' + pages.MENU_SEND + '", then yes):')
    print('       ' + pages.write_send_page(state))
    print('  2. Or run "send" and let this tool send them all. ' + outbound.SMTP_HELP)
    print('\nTip: a separate free address just for this keeps their replies out of your real inbox.')


def do_forms(state, limit=10, match=''):
    tracker.prepare_forms(state, limit, match)
    waiting = [r for r in state['requests'].values() if records.form_waiting(r)]
    if not waiting:
        print('\nNo form-only brokers' + (' matching "' + match + '"' if match else '') + ' waiting. Either you did them all, or run "brokers" first.')
        want = str(match or '').strip().lower()
        if want and roster.apps_avoided(state):
            skipped_apps = [b['name'] for k, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower())
                            if roster.is_app(k) and not b.get('same_as') and not b.get('email') and addresses.form_url(b) and want in b['name'].lower()]
            if skipped_apps:
                print('Skipped app-* platform' + 's' * (len(skipped_apps) != 1) + ' (app-* platforms are turned off; run "apps on" to allow named ones): '
                      + ', '.join(skipped_apps[:5]) + (' ... and ' + str(len(skipped_apps) - 5) + ' more' if len(skipped_apps) > 5 else '') + '.')
        return
    print('\n' + str(len(waiting)) + ' brokers insist on their own form. Of course they do.')
    print('Open this page. It has each form and your details ready to paste:\n  ' + pages.write_forms_page(state))
    print('You press submit and you do the CAPTCHA. Then run "sent" with the references you finished (in the menu: "' + pages.MENU_SEND + '", then yes).')
    print('If a form demands a photo of your ID, close the tab and run "noid" with its reference. The request carries on without it.')
    print('If the form fails, run "formproblem REF broken". To decline other required personal details, run "formproblem REF details".')


def mail_password(profile, protocol):
    return mailsettings.password(profile, protocol) or prompts.read_prompt('App password for ' + profile['email'] + ' (not saved): ', secret=True)


def do_send(state, limit=20):
    profile = person.need_profile(state)
    if not tracker.send_queue(state, limit):
        done = []
    elif mailsettings.load(profile).get('transport') in cloudmail.PROVIDERS:
        done = tracker.send_all(state, limit, interactive=True)
    else:
        if not outbound.smtp_host(person.need_profile(state)):  # a provider it does not know (issue #44): ask, the way it asks for the password
            host = prompts.ask('Sending (SMTP) server (host or host:port) for ' + addresses.email_domain(state['profile']['email']) + ', from your provider\'s help pages (Enter if you do not know it)')
            if host:  # never guessed; kept for this run only, so "inbox" in the same session finds it too
                mailsettings.endpoint(state['profile'], 'SMTP', env={**os.environ, 'FDB_SMTP_HOST': host})
                os.environ['FDB_SMTP_HOST'] = host
        outbound.check_sign_in(state['profile'])
        password = mail_password(state['profile'], 'SMTP') if outbound.smtp_host(state['profile']) else None
        done = tracker.send_all(state, limit, password)
    if done:
        print('Sent: ' + ', '.join(done) + '\nThe clock is running. They hate that.')
    else:
        print('No email to send with this limit.' if limit <= 0 else 'No email is waiting for automatic sending.')
        forms_hint(state)
    held = tracker.held(state)
    if held:
        print('\nNot sent: ' + ', '.join(sorted(set(held.values()))) + '. ' + tracker.HELD + '\n  ' + pages.write_send_page(state))


def send_menu(state):
    """The menu's send step. The free way is the send page's buttons, and the menu had no way to say they were used: a
    letter sent from the page stayed a draft, nothing chased it, and the broker's reply to it was refused (issue #96)."""
    if records.unsent(state) or any(records.form_waiting(r) for r in state['requests'].values()):
        question = ('Did you already send letters or submit forms yourself?' if state.get('simplelogin') else
                    'Did you send them yourself, with the buttons on your send page or forms page?')
        if prompts.ask('\n' + question + ' (y/N)').lower() in ('y', 'yes'):
            refs = prompts.ask('Which ones? Their references, with spaces between them (Enter for every letter on your send page)').split()
            print('Marked as sent: ' + (', '.join(tracker.record_sent(state, refs or ['all'])) or 'nothing') + '\nThe clock is running. They hate that.')
            return
    do_send(state)


def do_reply(state, ref=None, file=None):
    if ref and not file and not re.fullmatch(r'req-[0-9a-f]{8}', ref) and Path(ref).is_file():
        ref, file = None, ref  # they gave the file and left the reference to be found in it
    if file:
        text = Path(file).read_text(encoding='utf-8', errors='replace')
    else:
        print('Paste the reply. Finish with a line containing only a dot.')
        text = ''.join(iter(lambda: (lambda line: '' if line.strip() == '.' else line)(sys.stdin.readline()), ''))
    if not ref and not replies.find_ref(state, text) and text.strip():
        maybe = replies.maybe_refs(state, text)  # issue 115: the broker rewrote the subject line and the reference went with it
        if maybe:
            print('\nThere is no reference in it, but it names a company you wrote to. It may answer:\n' + ''.join('  ' + str(n) + '. ' + replies.about(state, key) + '\n' for n, key in enumerate(maybe, 1)))
        answer = prompts.ask('Which request is this about? Type its number, or the req-... reference' if maybe else
                             'Which request is this about (the req-... reference in the subject line; "find" with the company\'s name shows it)')
        number = prompts.menu_number(answer, len(maybe))
        ref = maybe[number - 1] if number else answer
    result = replies.read_reply(state, ref, text)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result['answer']:
        answer = result['answer']
        if answer.get('to') and state.get('simplelogin'):
            print('\nReview your answer here, then run "send" to use SimpleLogin.\n  ' + pages.write_send_page(state))
        elif answer.get('to'):
            print('\nYour answer is written. Reply to their email with this text. It is also on your send page:\n  ' + pages.write_send_page(state) + '\n\n' + answer['body'])
        else:
            print('\nYour answer is written. Reply to their email with this text:\n\n' + answer['body'])


def do_chase(state):
    out = tracker.chase(state)
    if not out['reminders'] and not out['complaints']:
        print('\nNobody to chase today. Come back when they are late. They will be late.')
    print(''.join('\nReminder for ' + item['broker'] + (' placed on your forms page.\n' if item.get('form') else ' written.\n') for item in out['reminders']), end='')
    if any(item.get('to') for item in out['reminders']):
        print('\nReview your reminders here, then run "send".\n  ' + pages.write_send_page(state))
    if any(item.get('form') for item in out['reminders']):
        print('\nSubmit the form reminders from your forms page, then run "sent" with their references:\n  ' + pages.write_forms_page(state))
    for item in out['complaints']:
        print('\n' + item['broker'] + ' ' + item['why'] + '.\nComplain to ' + item['regulator'] + '. ' + item['how'] + '\nInclude: ' + item['include'])


def do_inbox(state):
    missing, found = [], []
    try:
        if mailsettings.load(person.need_profile(state)).get('transport') in cloudmail.PROVIDERS:
            found = inbound.inbox(state, missing=missing, interactive=True, found=found)
        else:
            inbound.imap_host(state['profile'])
            found = inbound.inbox(state, mail_password(state['profile'], 'IMAP'), missing=missing, found=found)
    except Exception:  # mail read before the stop is marked as read and no later run shows it, so it is shown before the error
        if found:
            print('\n\n'.join(item['broker'] + ': ' + item['meaning'] for item in found) + '\n\nReading stopped after these:')
        raise
    print('\n\n'.join(item['broker'] + ': ' + item['meaning'] for item in found) or 'No new replies.')
    if missing:
        print('\n' + inbound.MISSING_FOLDERS + ', '.join(missing))
    if any(item['answer'] and item['answer'].get('to', True) for item in found):
        print('\nReview your answers here, then run "send".\n  ' + pages.write_send_page(state))


def do_more(state):
    print('\n' + ('\n\n'.join(person.more(state)) or 'Nothing checked for where you live yet. The letters are still yours to send.'))


PYPI = 'https://pypi.org/pypi/fuck-data-brokers/json'


def how_installed(package=None, prefix=None):
    """How this copy got here: (way, the line that gets the newest). A release's number is set only when PyPI's copy is
    built, so a copy run from the repository's own files says 1.0.0 whatever its age, and cannot tell how old it is."""
    package, prefix = Path(package or Path(__file__).resolve().parent), Path(prefix or sys.prefix)
    top = package.parent.parent
    if package.parent.name == 'src' and (top / 'fuck_data_brokers.py').is_file():
        if 'Cellar' in package.parts:  # Homebrew installs the launcher and src from PyPI's source copy
            return 'homebrew', 'brew upgrade fuck-data-brokers'
        return ('git', 'git -C "' + str(top) + '" pull') if (top / '.git').exists() else ('download', 'pip install fuck-data-brokers')
    parts = {part.lower() for part in prefix.parts}
    if 'pipx' in parts:
        return 'pipx', 'pipx upgrade fuck-data-brokers'
    if 'archive-v0' in parts:  # uvx keeps the copy it ran in its cache
        return 'uvx', 'uvx fuck-data-brokers@latest'
    if {'uv', 'tools'} <= parts:
        return 'uv', 'uv tool upgrade fuck-data-brokers'
    return 'pip', 'pip install -U fuck-data-brokers'


def version_line():
    return 'fuck_data_brokers ' + VERSION + (' (an undated copy from the repository)' if how_installed()[0] in ('download', 'git') else '')


def newer(installed, latest):
    """True when PyPI's newest release, `latest`, comes after `installed`, the version running here. Both look like
    1.0.0 or 1.0.0.post202612081119: a list update is a post-release stamped with the minute it was built."""
    def rank(version):  # 1.0.0 < 1.0.0.post202612081119 < 1.0.1, the order publish.yml numbers releases in
        release, _, post = version.partition('.post')
        numbers = [int(part) for part in release.split('.')]
        while numbers and numbers[-1] == 0:  # 1.0 and 1.0.0 are the same release
            numbers.pop()
        return numbers, int(post) if post else -1
    try:  # a copy AHEAD of PyPI's answer (its JSON can lag a minute behind a release pip already installed) is not told to go back
        return rank(latest) > rank(installed)
    except ValueError:  # a kind of number this project never publishes: any difference is worth mentioning
        return latest != installed


def do_update(state=None):
    """Which version this is, whether PyPI has a newer one, and the one line that gets it. It only looks: the person's
    own installer fetches and checks the new copy, and the tool never changes its own files (issue #101)."""
    way, line = how_installed()
    data = os.environ.get('FDB_HOME') or str(Path.home() / '.fuck_data_brokers')
    if way == 'download':
        print('This copy came from a download of the repository. Those copies do not record when they were made, so this one\n'
              'cannot tell whether a newer one is out. Install it once with pip, and "update" can tell you from then on:\n    ' + line +
              '\nYour details, letters and replies stay where they are, in ' + data + '.')
        return
    if way == 'git':
        print('This copy is a clone of the repository. The newest version is one pull away:\n    ' + line)
        return
    asked = urllib.request.Request(PYPI, headers={'User-Agent': 'fuck_data_brokers/' + VERSION + ' (checks for a newer version)', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(asked, timeout=15) as answer:  # nosec B310
            latest = str(json.loads(answer.read(32 * 1024 * 1024))['info']['version'])
            if not re.fullmatch(r'[0-9A-Za-z.+!-]{1,60}', latest):
                raise ValueError('its answer was not a version number')
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as problem:
        raise errors.Oops('Could not ask PyPI for the newest version (' + str(problem) + '). Nothing was changed.')
    if not newer(VERSION, latest):
        print('This is version ' + VERSION + ', the newest on PyPI.')
        return
    print('This is version ' + VERSION + '. PyPI has a newer one, ' + latest + '. Get it with:\n    ' + line +
          ('\nHomebrew\'s copy follows PyPI once a day, so it can be up to a day behind.' if way == 'homebrew' else '') +
          '\nYour details, letters and replies stay where they are, in ' + data + '.')


PWNED_RANGE = 'https://api.pwnedpasswords.com/range/'


def times_leaked(password):
    """How many times Have I Been Pwned has seen this exact password in leaks. Only the first five characters of its
    SHA-1 fingerprint leave this computer. The service answers with every fingerprint that starts with them, padded
    with dummies so even the answer's size says nothing, and the match is made here."""
    fingerprint = hashlib.sha1(password.encode('utf-8')).hexdigest().upper()  # nosec B324: the service's lookup format, not a password store
    asked = urllib.request.Request(PWNED_RANGE + fingerprint[:5], headers={'User-Agent': 'fuck_data_brokers/' + VERSION + ' (password leak check)', 'Add-Padding': 'true'})
    try:
        with urllib.request.urlopen(asked, timeout=15) as answer:  # nosec B310
            lines = [line.strip() for line in answer.read(4 * 1024 * 1024).decode('ascii').splitlines() if line.strip()]
    except (OSError, ValueError, http.client.HTTPException) as problem:
        raise errors.Oops('Could not ask Have I Been Pwned (' + str(problem) + '). At most the first five characters of the fingerprint went out.')
    if not lines or not all(re.fullmatch(r'[0-9A-F]{35}:[0-9]+', line) for line in lines):  # a captive portal's page is not "never leaked"
        raise errors.Oops('Have I Been Pwned answered with something that is not its list of fingerprints. Nothing was decided; try again later.')
    return next((int(line[36:]) for line in lines if line[:35] == fingerprint[5:]), 0)  # padding lines count 0


def verdict(count):
    """What to tell the person once the count is in."""
    if count:
        return 'Leaked. This exact password shows up ' + format(count, ',') + ' times in known breaches. Change it everywhere you use it.'
    return 'Not in any known leak. That means nobody has leaked it yet, not that it is a good password.'


def do_password(state=None):
    """Asks for a password without showing it, checks it, and forgets it. It is never kept or written anywhere, and
    MCP has no tool for it: an AI that drives this tool would read the password."""
    print('Check whether a password of yours is in a known leak. It is not shown, not kept, and never leaves this computer:\n'
          'only the first five characters of its SHA-1 fingerprint go to Have I Been Pwned.')
    password = prompts.read_prompt('Password (Enter to skip): ', secret=True)
    if not password:
        print('Nothing checked.')
        return
    print(verdict(times_leaked(password)))


def attempt(action, gap=''):
    try:
        return action() and 0 or 0  # whatever a command returns, working is 0
    except errors.Oops as problem:
        print(gap + str(problem))
    except (EOFError, KeyboardInterrupt):
        print('\nStopped. Nothing was lost.')
        return 130
    except (OSError, smtplib.SMTPException) as problem:
        print(gap + outbound.explain(problem))
    return 1


def do_update_list(args):
    try:
        files = dict(item.split('=', 1) for item in args.files)
        if any(key not in [source['key'] for source in registry.SOURCES] for key in files) or any('=' not in item for item in args.files):
            raise errors.Oops('Use --from KEY=FILE with one of: ' + ', '.join(source['key'] for source in registry.SOURCES))
        report = registry.write_list(args.file, files)
    except (errors.Oops, ValueError) as problem:
        print(str(problem))
        return 1
    print(''.join(label + name + '\n' for label, key in (('new:  ', 'new'), ('gone: ', 'gone'), ('problem: ', 'problems')) for name in report[key]) + report['line'])
    return 0


def do_find(state, text):
    found = roster.find_brokers(state, text)
    shown = tracker.request_states(state)
    # Issue 115: each letter's reference under its company, for a reply whose subject line lost it.
    print(''.join('  ' + broker['name'] + '  <' + (broker['email'] or 'no email, form only') + '>  ' + broker['status'] + '\n'
                  + ''.join('      ' + '  '.join(part for part in (r['ref'], 'sent ' + r['sent'] if r['sent'] else '', shown[r['ref']], 'their number ' + r['theirs'] if r['theirs'] else '') if part) + '\n' for r in broker['requests'])
                  for broker in found['brokers'])
          + str(found['matching']) + ' brokers match.' + (' Showing the first 50.' if found['matching'] > 50 else ''))


def do_list(state, text='', page=1, hide=False, theirs=None):
    """Every request on one line, with the broker's own number for it (issue 115)."""
    if theirs:
        request = tracker.set_their_ref(state, theirs[0], theirs[1])
        return print('Noted: ' + request['ref'] + ' is ' + request['their_ref'] + ' to them.')
    shown = tracker.listing(state, text, page, hide)
    if not shown['rows']:
        return print('No requests' + (' to a company whose name contains "' + text + '"' if text else ' yet. Run "letters" to write the first ones') + '.')
    head = {'ref': 'reference', 'sent': 'sent', 'state': 'where it stands', 'theirs': 'their number', 'company': 'company'}
    rows = [head] + [dict(row, sent=row['sent'] or 'not sent') for row in shown['rows']]
    width = {key: max(len(row[key]) for row in rows) for key in ('ref', 'sent', 'state', 'theirs')}
    print(''.join('  ' + '  '.join(row[key].ljust(width[key]) for key in width) + '  ' + row['company'] + '\n' for row in rows)
          + str(shown['requests']) + (' request.' if shown['requests'] == 1 else ' requests.') + (' Page ' + str(shown['page']) + ' of ' + str(shown['pages']) + '.' if shown['pages'] > 1 else '')
          + (' Next: list --page ' + str(shown['page'] + 1) + '.' if shown['page'] < shown['pages'] else '')
          + ('' if hide else ' Their number shows once a reply gives one; "list --theirs REF NUMBER" notes one by hand.'))


def do_skip(state, text, undo):
    done = roster.skip_brokers(state, text, undo)
    if 'set_aside' in done:
        return print('Set aside, not sent: ' + (', '.join(done['set_aside']) or 'nothing was waiting to go for that request') + '.')
    names = done['brokers']
    print(('No longer skipping ' if undo else 'Skipping ') + str(len(names)) + ' brokers' + (': ' + ', '.join(names[:8]) + (' ...' if len(names) > 8 else '') if names else '.'))


def do_business(state, switch=None):
    """Turn letters to work-contact sellers on or off. From the menu (no switch given) it explains and asks."""
    if switch is None:
        now = roster.business(state)
        print('\n' + now['what'] + '\n\nRight now they are ' + ('written to.' if now['written_to'] else 'not written to.'))
        switch = {'y': 'on', 'n': 'off'}.get(prompts.ask('Write to them? (y/n, Enter to leave it as it is)').lower()[:1], '')
    done = roster.business(state, {'on': True, 'off': False}.get(switch))
    print(str(done['companies']) + ' companies on your list sell work contacts. They are ' + ('written to: the next "letters" or "auto" includes them.' if done['written_to'] else 'not written to.')
          + ('' if switch else ' Run "business on" or "business off" to change it.'))


def do_apps(state, text='', off=False, on=False):
    """View social media, shops and big tech (app-*) pages, or turn avoiding all app-* emails and forms on or off."""
    if off and on:
        raise errors.Oops('Choose either --off or --on, not both.')
    raw = str(text or '').strip()
    if (off or on) and raw:
        raise errors.Oops('Use "apps --off" or "apps --on" by itself to change the setting, or "apps TEXT" to search platforms.')
    if not off and not on and raw.lower() in ('off', 'on'):
        off, on, raw = raw.lower() == 'off', raw.lower() == 'on', ''
    if off or on:
        done = roster.app_policy(state, True if off else False)
        if done['avoid_apps']:
            counts = (' (' + str(done['platforms']) + ' platforms, ' + str(done['with_email']) + ' with email)' if done['platforms'] else '')
            print('\nApp platforms (app-*): OFF — avoiding all app-* entries' + counts + '.')
            print('No new letters or forms will be written to any app-* platform, even with --match. Requests already sent carry on.')
            if done['removed_drafts']:
                print('Removed ' + str(done['removed_drafts']) + ' unsent app-* draft' + 's' * (done['removed_drafts'] != 1) + '.')
            print('Run "apps on" (or "apps --on") to allow named app-* platforms again.')
        else:
            print('\nApp platforms (app-*): ON only when named with --match.')
            print('Plain "letters", "forms" and "auto" still skip them. Run "apps off" (or "apps --off") to avoid all app-* platforms completely.')
        return
    if roster.apps_avoided(state):
        print('\nApp platforms (app-*): OFF — avoiding new app-* letters and forms. Run "apps on" to allow named ones.')
    else:
        print('\nApp platforms (app-*): ON only when named with --match. Run "apps off" to avoid all app-* entries.')
    prompts.show(roster.apps(state, raw))


def apps_menu(state):
    """Show the platforms' own pages first, then offer the switch below them."""
    prompts.show(roster.apps(state))
    now = roster.app_policy(state)
    counts = (' (' + str(now['platforms']) + ' platforms, ' + str(now['with_email']) + ' with email)' if now['platforms'] else '')
    print('\n' + now['what'])
    if now['avoid_apps']:
        print('\nRight now: avoiding all app-* platforms' + counts + ' (no new app-* letters or forms; requests already sent carry on).')
    else:
        print('\nRight now: app-* platforms' + counts + ' are written to only when named with --match.')
    choice = {'y': 'on', 'n': 'off'}.get(prompts.ask('Allow writing to app-* platforms when named with --match? (y/n, Enter to leave it as it is)').strip().lower()[:1], '')
    if choice:
        do_apps(state, off=choice == 'off', on=choice == 'on')


def do_noid(state, ref):
    result = tracker.form_demands_id(state, ref)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and on your send page:\n  ' + pages.write_send_page(state) + '\n\n' + result['answer']['body'])


def do_form_problem(state, ref=None, reason=None):
    ref = ref if ref is not None else prompts.ask('Request reference (req-...)')
    if reason is None:
        reason = prompts.ask('Type broken for a failed form or verification link, details to decline extra information, or retry to resume').lower()
    result = tracker.form_problem(state, ref, reason)
    if result['answer']:
        print('\nA follow-up is ready for review. Nothing has been sent. Use "send" to send queued mail.')
        print(pages.write_send_page(state))
    elif reason == 'retry':
        print('\nThe request is open again.')
        if records.form_waiting(state['requests'][result['ref']]):
            print(pages.write_forms_page(state))
    else:
        print('\nThis request is on hold. There is no working email thread to follow up on. '
              'Check the broker’s privacy page for another route. Use "formproblem" with the saved reference and "retry" to resume.')


def do_checkform(state, ref, url=''):
    found = formcheck.form_check(state, ref, url)
    print('\n' + found['broker'] + ': ' + found['url'] + '\n' + found['meaning'])
    for field in found['fields']:
        if field['required'] != 'no' or field['asks'] not in ('', *formcheck.LETTER_GIVES):
            print('  ' + {'yes': 'required ', 'sometimes': 'sometimes', 'no': 'optional '}[field['required']] + '  ' + field['label'] + ('  (' + field['asks'] + ')' if field['asks'] else ''))


def do_auto(state, limit, send, read):
    done = tracker.routine(state, limit, send, read)
    for label, value, page in [('Brokers new to the list: ', done['new_brokers'], None), ('Letters written:         ', done['letters_written'], None), ('Reminders written:       ', done['reminders_written'], None),
                               ('Sent:                    ', sum('(bounced' not in s for s in done['sent']), None), ('Waiting for you to send: ', done['waiting_to_send'], 'send_page'), ('Forms waiting for you:   ', done['forms_waiting'], 'forms_page')]:
        print(label + str(value) + ('   ' + done[page] if page and value else ''))
    if done['complaints_ready']:
        print('Brokers to complain about: ' + str(done['complaints_ready']) + '   run "chase" to see where')
    print('\n'.join(done['notes']), end='\n' if done['notes'] else '')
