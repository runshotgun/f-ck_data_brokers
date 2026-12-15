"""Each request from draft to done: writing, sending, chasing, the whole routine, and where things stand."""

import os
import smtplib

from . import addresses, clock, cloudmail, errors, formcheck, inbound, laws, mailsettings, outbound, pages, person, records, replies, roster, simplelogin, storage, templates


def prepare(state, limit=20, match='', forms=False, everything=False):
    """Write first letters for brokers that have an email address and no request yet. `match` keeps it to
    brokers whose name contains that text. With `forms`, it is the brokers with no email address instead."""
    profile, law = person.need_profile(state), person.law_of(state)
    # A broker that said "done" or "nothing here" is asked again after AGAIN_DAYS: they buy the same data again. No law sets the number.
    asked = {r['broker'] for r in state['requests'].values() if forms or r['state'] not in ('done', 'no_record') or r['sent_at'] > clock.now() - AGAIN_DAYS * clock.DAY}
    asked |= {state['brokers'][key].get('same_as') for key in asked if key in state['brokers']} - {None}  # a letter to one copy of a company asks the company
    skipped, want, made = set(state.get('skip', [])), str(match or '').strip().lower(), []
    for key, broker in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()):
        if len(made) >= limit:
            break
        if key in asked or key in skipped or broker.get('same_as') or want not in broker['name'].lower() or not app_ok(state, key, want) or profile['place'] not in broker.get('only', laws.PLACES) or not business_ok(state, broker, want) or (broker.get('email') or not addresses.form_url(broker) if forms else not broker.get('email')):
            continue
        ref = records.new_ref()
        mine = person.for_broker(profile, broker)
        subject, body = write_letter(mine, broker, key, law, ref, forms, everything)
        request = {'ref': ref, 'broker': key, 'law': law, 'state': 'draft', 'subject': subject, 'body': body, 'sent_at': 0, 'due_at': 0, 'answers': []}
        request.update({'via': 'form'} if forms else {'draft': outbound.write_draft(mine, broker['email'], subject, body, ref, 'request')})
        records.log(request, 'Form sheet written.' if forms else 'Letter written.')
        state['requests'][ref] = request
        made.append(request)
    return made


def app_ok(state, key, want):
    """A platform (app-*) is never written to unless named with --match, and never at all when app emails are off."""
    if not roster.is_app(key):
        return True
    return not roster.apps_avoided(state) and bool(want)


def business_ok(state, broker, want):
    """Issue #94: a company that sells the contact details of people at work (B2B lists for sales teams) is a class of
    its own. It gets a letter only when the person asked for that class. Any other broker is always fine here.
    state.get('business') is True once they ran "business on"; `want` is the text given to letters --match, lower case, '' if none.
    Naming one in full writes to that one only: a word that merely appears in its name ("data") never opens the class."""
    return not broker.get('business') or bool(state.get('business')) or want == broker['name'].lower()


def write_letter(profile, broker, key, law, ref, forms, everything=False):
    """A first letter, or the text for the broker's own form. A platform letter asks for everything only when told to."""
    if forms:
        return laws.LAW_NAME[law] + ' [' + ref + ']', templates.form_text(profile, law, ref, key)
    return templates.first_letter(profile, broker, law, ref, everything if key.startswith('app-') else None)


def not_gone_out(request):
    """True for a request whose letter or form text no broker has seen yet, so it can still be written again:
    a first letter or form sheet not sent, or the form waiting after a first letter bounced."""
    return not request['sent_at'] and request['state'] in ('draft', 'form', 'form_blocked')


def redraft(state):
    """Your details changed (issue #52): every letter and form text that has not gone out is written again from them,
    so no broker is sent an old name, address or law. One for a broker that holds no one from where you live now is dropped."""
    profile, law, done = person.need_profile(state), person.law_of(state), []
    for ref, request in list(state.get('requests', {}).items()):
        broker, forms = state.get('brokers', {}).get(request['broker']), records.form_waiting(request) or request['state'] == 'form_blocked'
        if not broker or not not_gone_out(request):
            continue
        if roster.apps_avoided(state) and roster.is_app(request['broker']):
            del state['requests'][ref]
            continue
        if profile['place'] not in broker.get('only', laws.PLACES):
            if not request['sent_at']:  # never reached them: thrown away, as forget() does. One that went out keeps its record.
                del state['requests'][ref]
            continue
        mine = person.for_broker(profile, broker)
        subject, body = write_letter(mine, broker, request['broker'], law, ref, forms, templates.APP_ALL in request['body'])
        if not forms and templates.ID_WALL in request['body']:  # it goes by email because their form demanded ID, and still says so
            body = templates.with_id_wall(body, ref)
        # A new plus word changes only the From line of the draft file, not the letter, so the file is read too.
        if (subject, body, law) == (request['subject'], request['body'], request['law']) and (forms or outbound.draft_sending(request.get('draft')) in (None, person.sending(mine))):
            continue
        request.update(law=law, subject=subject, body=body, **({} if forms else {'draft': outbound.write_draft(mine, broker['email'], subject, body, ref, 'request')}))
        records.log(request, 'Written again with your new details.')
        done.append(ref)
    for item in state.get('mail', []):  # a queued reminder or notice: its text stays, its draft file takes the new From line
        request = state['requests'].get(item['ref'])
        broker = request and state.get('brokers', {}).get(request['broker'])
        path = broker and broker.get('email') and storage.outbox(item['ref'] + '-' + item['label'] + '.eml')
        if path and outbound.draft_sending(path) not in (None, person.sending(person.for_broker(profile, broker))):
            outbound.write_draft(person.for_broker(profile, broker), broker['email'], item['subject'], item['body'], item['ref'], item['label'])
    return done


def prepare_forms(state, limit=10, match=''):
    """For brokers with no email address: the form you fill in yourself, with everything ready to paste.
    You are the person, so you press submit and you do any CAPTCHA. Nothing is bypassed and nothing is submitted for you."""
    return prepare(state, limit, match, forms=True)


def first_wait(law, sent):
    """A reminder interval, not an exact legal deadline. Pause over the New Zealand summer break."""
    days = laws.DEADLINE_DAYS[law]
    if law == 'nz_privacy':
        elapsed = 0
        while days:
            elapsed += 1
            if '01-15' < clock.day(sent + elapsed * clock.DAY)[5:] < '12-25':
                days -= 1
        return elapsed
    return days


def mark_sent(state, refs):
    """Record what the person sent themselves. A reference stands for what waits to go for that request: its first
    letter or form, or its follow-up; REF:LABEL names one of several follow-ups waiting under it."""
    wanted = list(dict.fromkeys(str(ref).strip().partition(':')[::2] for ref in refs))
    first = lambda ref, label: not label and state['requests'].get(ref, {}).get('state') in ('draft', 'form')
    # Every reference is checked before any is recorded: one that does not say which of its emails went records nothing.
    picks = [(ref, None if first(ref, label) else records.follow_up(state, ref, label, 'sent')) for ref, label in wanted]
    done = []
    for ref, pick in picks:
        request = state['requests'].get(ref)
        if not pick and request and request['state'] in ('draft', 'form'):
            reminder = bool(request.get('reminded'))
            words = ('Reminder form' if reminder else 'Form') + ' submitted' if records.form_waiting(request) else 'Sent'
            request.pop('email_body', None)
            days = SILENCE_DAYS if reminder else first_wait(request['law'], clock.now())
            request.update(state='sent', sent_at=request['sent_at'] or clock.now(), due_at=clock.now() + days * clock.DAY, **({'reminded': clock.now()} if reminder else {}))
            records.log(request, words + '. They have until ' + clock.day(request['due_at']) + '.')
            done.append(ref)
        done += records.clear_mail(state, pick or (lambda item: item['ref'] == ref))
    return done


HELD = ('An assistant added these companies, so nobody has checked their addresses, and the tool does not send to them on its own. '
        'Their letters are on your send page: look at each address and send it yourself, or run "add" with the same name and address to say you have seen it.')


def held(state):
    """Mail waiting for a company an assistant added and the person has not seen: {reference: company}."""
    return {item['ref']: item['broker'] for item in records.unsent(state) if state['brokers'][state['requests'][item['ref']]['broker']].get('unseen')}


def send_queue(state, limit):
    """Only mail the tool can send now. Follow-ups do not count against the first-letter limit."""
    blocked = held(state)
    items = [item for item in records.unsent(state) if item['ref'] not in blocked]
    return [i for i in items if i['label'] != 'request'] + [i for i in items if i['label'] == 'request'][:max(0, limit)]


def send_all(state, limit=20, password=None, interactive=False):
    """Send what is waiting: follow-ups first, then first letters, up to the limit. Each one is recorded the moment
    the mail server accepts it and the record is saved, so stopping half way never sends anything twice.
    An address the server refuses is a bounce, as if they had written back, and never holds up the rest."""
    profile = person.need_profile(state)
    items, done = send_queue(state, limit), []
    items = [dict(i, **dict(zip(('sender', 'reply_to'), person.sending(person.for_broker(profile, state['brokers'][state['requests'][i['ref']]['broker']]))))) for i in items]

    def accepted(item, bounced=False):
        request = state['requests'][item['ref']]
        if bounced and item.get('relay'):
            raise errors.Oops('The mail server rejected the SimpleLogin reverse alias. The broker address and queued letter are unchanged.')
        if bounced:  # as a bounce reply: their form if they have one, otherwise the address is dead
            records.clear_mail(state, lambda m: m['ref'] == item['ref'], sent=False)
            request['bounced_to'] = item['to']
            request.update(state='form', via='form', body=templates.form_text(profile, request['law'], item['ref'])) if addresses.form_url(state['brokers'][request['broker']]) else request.update(state='bounced')
            records.log(request, 'Bounced: ' + item['to'] + ' does not exist.')
            done.append(item['ref'] + ' (bounced: ' + item['to'] + ' does not exist)')
            storage.save(state)
            return
        if item.get('message_id'):  # the last few IDs its letters went out with: a bounce that carries one is believed
            request['sent_ids'] = (request.get('sent_ids') or [])[-9:] + [item['message_id']]
        if item['label'] == 'request':
            mark_sent(state, [item['ref']])
            done.append(item['ref'])
        else:
            done.extend(records.clear_mail(state, lambda m: m['ref'] == item['ref'] and m['label'] == item['label']))
        storage.save(state)

    settings = mailsettings.load(profile)
    try:
        if not items:
            return done
        if state.get('simplelogin'):
            items = (simplelogin.route(state, item) for item in items)
        if settings.get('transport') in cloudmail.PROVIDERS:
            outbound.api_send(cloudmail.connect(settings, interactive), profile, items, accepted)
        else:
            outbound.smtp_send(profile, items, password, accepted)
    except errors.Oops as problem:
        if done:
            raise errors.Oops(str(len(done)) + ' recorded before stopping. ' + str(problem)) from None
        raise
    except (OSError, smtplib.SMTPException) as problem:
        if done:
            raise errors.Oops(str(len(done)) + ' sent and recorded, then it stopped: ' + outbound.explain(problem) + ' Run "send" again for the rest; nothing will be sent twice.')
        if outbound.limited(problem):  # said plainly to the person and to an AI over MCP, not as a raw server code
            raise errors.Oops(outbound.explain(problem)) from None
        raise
    return done


def form_problem(state, ref, reason):
    """Report a problem by choice. Reading a form or a verification email never triggers this."""
    profile = person.need_profile(state)
    ref = str(ref or '').strip()
    request = state['requests'].get(ref)
    if not request:
        raise errors.Oops('No request with reference ' + ref + '.')
    broker = state['brokers'][request['broker']]
    # Use the saved reference for instructions, never a value pasted at the prompt.
    ref = request['ref']
    result = {'ref': ref, 'broker': broker['name'], 'kind': 'form_' + reason, 'answer': None}
    if request['broker'] in state.get('skip', ()):
        raise errors.Oops('You skipped this broker. Nothing was changed.')
    if not request['sent_at'] and roster.apps_avoided(state) and roster.is_app(request['broker']):
        raise errors.Oops('App platforms are currently excluded.')
    if reason == 'retry':
        if request['state'] != 'form_blocked':
            raise errors.Oops('Only a request on hold can be resumed.')
        request['state'] = request.pop('form_previous')
        records.log(request, 'Form problem set aside. Resumed the request.')
        result['meaning'] = 'The request is back on your forms page.' if records.form_waiting(request) else 'The request is open again.'
        return result
    if reason not in ('broken', 'details'):
        raise errors.Oops('Choose broken, details or retry.')
    if not (records.form_waiting(request) or (request['sent_at'] and request['state'] in ('sent', 'acknowledged', 'answered'))):
        raise errors.Oops('Choose a pending form or an open request you already sent. See "list".')
    if result['kind'] in request['answers']:
        raise errors.Oops('You already reported this problem to the broker.')
    if any(m['ref'] == ref and m['label'] != 'reminder' for m in state.get('mail', [])):
        raise errors.Oops('This request already has mail waiting. Review it before writing another answer.')

    # A registry can still list an address that bounced. Older records only have the log.
    to = broker.get('email')
    bounced = (request['bounced_to'] == to if 'bounced_to' in request else
               any('  Reply: bounced.' in line or '  Bounced: ' in line for line in request.get('log', ())))
    previous = request['state']
    if not request['sent_at'] or not to or bounced:
        request.update(state='form_blocked', form_previous=previous)
        result['meaning'] = ('This request is on hold. There is no working email thread to follow up on. '
                             'Check the broker’s privacy page for another route. Run "formproblem ' + ref + ' retry" to resume.')
    else:
        kind = result['kind']
        subject, body = templates.answer_letter(profile, broker, request['law'], request, kind)
        draft = records.queue(state, profile, broker, ref, 'answer-' + kind, subject, body)
        request['answers'].append(kind)
        request.update(state='form_followup', form_previous=previous)
        result['answer'] = {'to': to, 'subject': subject, 'body': body, 'draft': draft, 'kind': kind}
        result['meaning'] = 'A follow-up is ready for review. Nothing has been sent. Use "send" to send queued mail.'
    records.clear_mail(state, lambda item: item['ref'] == ref and item['label'] == 'reminder', sent=False)
    records.log(request, ('Form or verification link broken.' if reason == 'broken' else 'Declined extra personal details.'))
    return result


WALL_WHY = 'takes requests only through a form that demands an identity document'


def form_demands_id(state, ref):
    """Their form wants a photo of your ID. Closing the tab is right, and it is not the end: the request goes on
    in writing, and if they still refuse it goes to the regulator. Refusing to hand over ID is not giving up."""
    profile = person.need_profile(state)
    request = state['requests'].get(str(ref or '').strip())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    if not (records.form_waiting(request) or (request.get('via') == 'form' and request['state'] in ('sent', 'acknowledged', 'answered'))):
        raise errors.Oops('That request is not waiting on a form.')
    if roster.apps_avoided(state) and roster.is_app(request['broker']) and not request['sent_at']:
        raise errors.Oops('App platforms (app-*) are currently excluded. Run "apps on" first if you want to email this platform.')
    broker = state['brokers'][request['broker']]
    profile = person.for_broker(profile, broker)
    records.log(request, 'Their form demands an identity document.')
    if request['sent_at'] and broker.get('email'):
        # They already have the request by email and sent you to the form: answer the demand as any ID demand.
        return replies.read_reply(state, request['ref'], 'Your form requires a government-issued photo ID.')
    result = {'ref': request['ref'], 'broker': broker['name'], 'kind': 'wants_id', 'answer': None}
    if broker.get('email'):
        subject, body = templates.first_letter(profile, broker, request['law'], request['ref'])
        body = templates.with_id_wall(body, request['ref'])
        request.pop('via', None)
        request.update(state='draft', subject=subject, body=body, draft=outbound.write_draft(profile, broker['email'], subject, body, request['ref'], 'request'))
        result['meaning'] = 'You did the right thing. Your request now goes to them by email instead, and says why. It is on your send page.'
        return result
    request['state'] = 'id_wall'
    regulator, how = laws.REGULATOR[request['law']]
    result['meaning'] = ('This broker publishes no email address and its only form demands your ID. ' +
                         ('That is a refusal. Complain to ' + regulator + '. ' + how if regulator else how))
    return result


SILENCE_DAYS, AGAIN_DAYS = 14, 180


def waiting_for_reply(request):
    # A successful opt-out settles a removal form. A letter also asked for deletion.
    return request['state'] in ('sent', 'acknowledged', 'answered') or (request['state'] == 'suppressed' and request.get('via') != 'form')


def chase(state):
    """Reminders for brokers that went quiet, and where to complain about the ones that refused twice or never answered."""
    profile, out, skipped = person.need_profile(state), {'reminders': [], 'complaints': []}, set(state.get('skip', []))
    queued = {item['ref'] for item in state.get('mail', [])}
    for request in [r for r in state['requests'].values() if r['broker'] not in skipped]:  # a broker you skip is never written to
        broker, waiting = state['brokers'][request['broker']], waiting_for_reply(request)
        if waiting and request['due_at'] and request['due_at'] < clock.now() and not request.get('reminded'):
            subject, body = templates.reminder_letter(profile, broker, request['law'], request)
            if broker.get('email'):
                request['reminded'] = clock.now()
                records.log(request, 'Reminder written.')
                out['reminders'].append({'ref': request['ref'], 'broker': broker['name'], 'to': broker['email'], 'subject': subject, 'body': body,
                                         'draft': records.queue(state, profile, broker, request['ref'], 'reminder', subject, body)})
            elif formcheck.request_form(state, request):
                request.update(state='form', via='form', body=body, reminded=clock.now())
                records.log(request, 'Reminder placed on your forms page.')
                out['reminders'].append({'ref': request['ref'], 'broker': broker['name'], 'form': formcheck.request_form(state, request), 'body': body})
            continue
        if request['ref'] in queued:  # a reminder or notice still waiting to go has not been ignored: nobody has it yet (issue 113)
            continue
        regulator, how = laws.REGULATOR[request['law']]
        why = ('refused twice and ignored the final notice' if 'final_notice' in request['answers'] and request.get('notice_due', 0) < clock.now() and request['state'] not in ('done', 'no_record', 'suppressed') else
               ('never answered' if request['state'] == 'sent' else 'did not carry it out') + ', even after a reminder' if waiting and request.get('reminded') and request['reminded'] + SILENCE_DAYS * clock.DAY < clock.now() else WALL_WHY if request['state'] == 'id_wall' else '')
        if why and regulator:
            out['complaints'].append({'ref': request['ref'], 'broker': broker['name'], 'why': why, 'regulator': regulator, 'how': how,
                                      'include': 'A screenshot of the form demanding the document, and the address of that page.' if why == WALL_WHY else
                                      'Your original request (' + clock.day(request['sent_at']) + '), anything the broker wrote back, and your reminder or final notice.'})
    return out


def routine(state, limit=20, send=False, read=False):
    """Everything that needs no decision from you, in one go: refresh the broker list, write the next letters,
    write reminders for brokers that are late, rebuild your pages, and send if you asked for that. Safe to run
    as often as you like and built to be put on a schedule; it never writes to the same broker twice."""
    person.need_profile(state)
    done = {'new_brokers': 0, 'letters_written': 0, 'forms_waiting': 0, 'reminders_written': 0, 'complaints_ready': 0, 'sent': [], 'notes': []}
    try:
        done['new_brokers'] = roster.load_brokers(state)['new']
    except Exception as problem:  # the list you already have is still good
        done['notes'].append('The broker list was not refreshed: ' + (str(problem) or type(problem).__name__)[:120])
    done['letters_written'] = len(prepare(state, limit))
    prepare_forms(state, limit)
    if read:
        found, missing, stopped = [], [], None
        try:
            found = inbound.inbox(state, missing=missing, found=found)
        except Exception as problem:  # whatever went wrong there, the rest of the run still happens
            stopped = (str(problem) or type(problem).__name__)[:200]
        if stopped is None or found:
            done['notes'].append(str(len(found)) + ' new replies read from your mailbox.')
        if stopped is not None:
            done['notes'].append(('Your mailbox was not read to the end: ' if found else 'Your mailbox was not read: ') + stopped)
        # Each mail is read once and then marked as read, also before a stop, so a scheduled run says what each one is, as
        # "inbox" does: mail it only lists (a reply that does not name your request) waits for you, and no later run shows it.
        done['notes'] += [item['broker'] + ' (' + item['ref'] + '): ' + item['meaning'] for item in found]
        if missing:
            done['notes'].append(inbound.MISSING_FOLDERS + ', '.join(missing))
    chased = chase(state)
    done['forms_waiting'] = sum(1 for r in state['requests'].values() if records.form_waiting(r))
    done['reminders_written'], done['complaints_ready'] = len(chased['reminders']), len(chased['complaints'])
    done['waiting_to_send'], done['send_page'], done['forms_page'] = len(records.unsent(state)), pages.write_send_page(state), pages.write_forms_page(state)
    if send:
        settings = mailsettings.load(state['profile'])
        if settings.get('transport') not in cloudmail.PROVIDERS and not os.environ.get('FDB_SMTP_PASS') and not settings.get('remember'):
            done['notes'].append('Nothing was sent: set FDB_SMTP_PASS to your app password to send on a schedule, or open the send page.')
        else:
            done['sent'] = send_all(state, max(limit, 20))  # letters already waiting go out whatever today's limit for new ones
            done['waiting_to_send'] = len(records.unsent(state))
    return done


STATE_WORDS = {'id_wall': 'their only form demands ID', 'form': 'they want their form filled in', 'draft': 'letter written, not sent', 'sent': 'sent, waiting', 'acknowledged': 'they said "received"', 'answered': 'you answered their excuse',
               'answer_waiting': 'answer written, not sent', 'refused': 'refused twice', 'bounced': 'their address is dead', 'done': 'they say deleted', 'no_record': 'they hold nothing',
               'suppressed': 'opted out, deletion unconfirmed', 'form_blocked': 'on hold, no email follow-up',
               'form_followup': 'form follow-up written, not sent'}


def request_states(state):
    """A draft can be a form sheet. Use the same words on the list, in search and in the totals."""
    waiting = {item['ref'] for item in state.get('mail', []) if item['label'].startswith('answer-')}
    shown = {}
    for request in state['requests'].values():
        key, ref = request['state'], request['ref']
        if key == 'draft' and records.form_waiting(request):
            shown[ref] = 'form sheet written, not submitted'
        elif key == 'answered' and ref in waiting:
            shown[ref] = STATE_WORDS['answer_waiting']
        else:
            shown[ref] = STATE_WORDS.get(key, key)
    return shown


def status(state):
    counts = {}
    for words in request_states(state).values():
        counts[words] = counts.get(words, 0) + 1
    brokers = state['brokers']
    return {'you': (state['profile'] or {}).get('name', ''), 'brokers_known': len(brokers), 'brokers_with_email': sum(1 for b in brokers.values() if b.get('email')),
            'requests': len(state['requests']), 'by_state': dict(sorted(counts.items())),
            'overdue': sum(1 for r in state['requests'].values() if waiting_for_reply(r) and r['due_at'] and r['due_at'] < clock.now()),
            'work_contact_sellers': 'written to' if state.get('business') else 'not written to (run "business on" to change it)',
            'app_platforms': 'excluded; no app-* emails or forms (run "apps on" to change it)' if roster.apps_avoided(state) else 'only when named with --match (run "apps off" to exclude all app-*)',
            'note':'A sent letter is not a deletion. "Done" means the broker said so.'}


def listing(state, text='', page=1, hide=False, size=50):
    """Every request on one line (issue 115): our reference, when it went, where it stands, the broker's own number for
    it once a reply gave one, and the company. By company, then by when the letter went. `hide` leaves the companies and
    their numbers out, for a list to share: the companies a person wrote to say a lot about that person."""
    want = str(text or '').strip().lower()
    company = lambda r: (state['brokers'].get(r['broker']) or {}).get('name', r['broker'])
    every = sorted(state['requests'].values(), key=lambda r: (company(r).lower(), r.get('sent_at') or 0, r['ref']))
    numbered = {key: n for n, key in enumerate(dict.fromkeys(r['broker'] for r in every), 1)}
    chosen = [r for r in every if want in company(r).lower()]
    pages = max(1, -(-len(chosen) // size))
    page = min(max(1, int(page or 1)), pages)
    shown = request_states(state)
    rows = [{'ref': r['ref'], 'sent': clock.day(r['sent_at']) if r.get('sent_at') else '', 'state': shown[r['ref']],
             'theirs': ('on record' if r.get('their_ref') else '') if hide else r.get('their_ref', ''),
             'company': 'company ' + str(numbered[r['broker']]) if hide else company(r)} for r in chosen[(page - 1) * size:page * size]]
    return {'requests': len(chosen), 'page': page, 'pages': pages, 'rows': rows}


def set_their_ref(state, ref, number):
    """The broker's own number for a request, given by hand: from a reply read somewhere else, or one the reader missed."""
    request = state['requests'].get(str(ref).strip())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '. "list" shows them all.')
    number = ' '.join(str(number).split())
    if not number or len(number) > 60:
        raise errors.Oops('Give their number as they wrote it, up to 60 characters.')
    request['their_ref'] = number
    records.log(request, 'Their reference, given by hand: ' + number + '.')
    return request


def record_sent(state, refs):
    if refs == ['all']:
        avoid = roster.apps_avoided(state)
        drafts = [r['ref'] for r in state['requests'].values() if r['state'] == 'draft' and r.get('via') != 'form' and state['brokers'][r['broker']].get('email') and not (avoid and not r.get('sent_at') and roster.is_app(r['broker']))]
        return mark_sent(state, drafts) + records.clear_mail(state, lambda item: True)
    return mark_sent(state, refs)
