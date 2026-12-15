"""The command line: every command, its options, and the entry point."""

import argparse
import sys

from . import commands, errors, mcp_server, menu, prompts, registry, replies, roster, simplelogin, storage, tracker


# Every command: its name, what it does, and what it takes.
COMMANDS = [
    ('setup', 'tell it who you are or configure mail', [
        ('--mail', dict(choices=['smtp', 'bridge', 'graph', 'gmail', 'clear'], help='configure SMTP and IMAP, Proton Mail Bridge or OAuth, or clear saved settings')),
        ('--simplelogin', dict(metavar='auto|ID|off', help='send through a new SimpleLogin alias per broker, a specific alias ID, or switch off')),
        ('--remember', dict(action='store_true', help='save mail credentials in the system password manager')),
        ('--plus', dict(metavar='WORD|-', help='send from you+WORD@ and ask each broker to reply to you+broker@, if your provider takes plus addresses; - switches it off'))]), ('brokers', 'download the public list of data brokers', []),
    ('add', 'add one broker by hand', [('name', {}), ('email', {}), ('website', dict(nargs='?', default=''))]),
    ('letters', 'write deletion letters as drafts', [('--limit', dict(type=int, default=20)), ('--match', dict(default='', help='only brokers whose name contains this text')), ('--everything', dict(action='store_true', help='for a platform you name with --match: ask for all of it, your account included'))]),
    ('apps', 'social media, shops and big tech (app-*): view their pages, or turn app-* emails off/on', [('text', dict(nargs='?', default='', help='part of a platform name, or "off" / "on" to toggle avoiding new app-* letters and forms')), ('--off', dict(action='store_true', help='avoid all app-* platforms: never draft new letters or forms for any app-* entry')), ('--on', dict(action='store_true', help='allow app-* platforms when named with --match'))]),
    ('find', 'look through the broker list by name', [('text', dict(nargs='?', default=''))]),
    ('list', 'every request on one line, with the broker\'s own number for it', [('text', dict(nargs='?', default='', help='only companies whose name contains this text')), ('--page', dict(type=int, default=1)),
                                                                              ('--hide', dict(action='store_true', help='leave out the companies and their numbers, to share the list')),
                                                                              ('--theirs', dict(nargs=2, metavar=('REF', 'NUMBER'), help='note the broker\'s own number for a request by hand'))]),
    ('skip', 'never write to brokers whose name contains this text; with a req-... reference, leave out the broker of an unsent first letter, or set aside what waits to go for that request (REF:LABEL for one of several)', [('text', {}), ('--undo', dict(action='store_true', help='stop skipping them'))]),
    ('business', 'companies that sell work contacts: off unless you turn it on', [('switch', dict(nargs='?', default='', choices=['', 'on', 'off']))]),
    ('noid', 'a form demanded your ID: carry the request on without it', [('ref', {})]),
    ('formproblem', 'draft a follow-up for a broken form or verification link, decline extra details, or resume a form on hold',
     [('ref', {}), ('reason', dict(choices=['broken', 'details', 'retry']))]),
    ('checkform', 'read a broker\'s form and say what it would take from you, before you fill it', [('ref', {}), ('url', dict(nargs='?', default='', help='another page of their form, if the one on record is wrong'))]),
    ('send', 'send the drafts from your own mailbox', [('--limit', dict(type=int, default=20))]),
    ('forms', 'brokers with no email: their form and your details, ready to paste', [('--limit', dict(type=int, default=10)), ('--match', dict(default='', help='only brokers whose name contains this text'))]),
    ('update-list', '(maintainers) write the bundled brokers.json', [('file', dict(nargs='?', default=str(registry.BUNDLED_LIST))), ('--from', dict(dest='files', action='append', default=[], metavar='KEY=FILE', help='a registry file downloaded by hand, for example or=oregon.csv'))]),
    ('sent', 'record that you sent drafts yourself', [('refs', dict(nargs='+', help='references, or "all"; REF:LABEL when several emails wait for one request'))]),
    ('reply', 'read a broker reply and get your answer', [('ref', dict(nargs='?', help='the req-... reference; leave out if the reply contains it')), ('file', dict(nargs='?', help='file with the reply text; otherwise paste it'))]),
    ('chase', 'reminders and complaint routes', []), ('share', 'print what you taught it, with nothing about you in it, to post as an issue', []),
    ('teach', 'it misread a reply: tell it what a few words meant, and it reads the next one itself', [('kind', {}), ('phrase', {})]),
    ('auto', 'the whole routine in one command; put it on a schedule', [('--limit', dict(type=int, default=20, help='how many new letters each run (default 20)')), ('--send', dict(action='store_true', help='also send using configured mail credentials')), ('--inbox', dict(action='store_true', help='also read replies from your mailbox'))]),
    ('inbox', 'read the brokers\' replies straight from your own mailbox; it only looks, unless FDB_IMAP_ARCHIVE is set', []),
    ('update', 'which version this is, and how to get a newer one; it changes nothing itself', []),
    ('password', 'is a password of yours in a known leak? only 5 characters of its fingerprint leave your computer', []),
    ('status', 'where things stand', []), ('more', 'free official steps beyond brokers, for where you live', []), ('mcp', 'run as an MCP server for your AI', []),
]


def main(argv=None):
    try:
        return run_cli(argv)
    except errors.QuitRequested:
        return 0


def run_cli(argv=None):
    parser = argparse.ArgumentParser(prog='fuck_data_brokers', description='Make data brokers delete you. Run with no command for the menu.',
                                     epilog='Set FDB_HOME to choose the folder for your records, drafts and pages. The default is ~/.fuck_data_brokers.')
    parser.add_argument('--version', action='version', version=commands.version_line())
    sub = parser.add_subparsers(dest='command')
    for name, text, takes in COMMANDS:
        command = sub.add_parser(name, help=text)
        for flag, options in takes:
            command.add_argument(flag, **options)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # a console that cannot print a broker's fancy apostrophe must not crash the tool
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass
    if args.command in (None, 'mcp', 'update-list'):
        return menu.menu() if not args.command else mcp_server.mcp_serve() if args.command == 'mcp' else commands.do_update_list(args)
    if args.command in ('update', 'password'):  # touch no state
        return commands.attempt(commands.do_update if args.command == 'update' else commands.do_password)
    try:
        with storage.one_at_a_time():
            return run_command(args)
    except errors.Oops as problem:  # another run is at work, or the state file cannot be read
        print(problem)
        return 1


def run_command(args):
    state = storage.load()
    if args.command not in ('brokers', 'auto'):  # these two bring the list up to date themselves, and say what came new
        roster.keep_current(state)
    if args.command == 'setup' and args.plus is not None:
        if args.mail or args.remember or args.simplelogin is not None:
            raise errors.Oops('Configure your mailbox and the plus word in separate setup commands.')
        commands.do_plus(state, args.plus)
        storage.save(state)
        return 0
    if args.command == 'setup' and args.simplelogin is not None:
        if args.mail or args.remember:
            raise errors.Oops('Configure your mailbox and SimpleLogin in separate setup commands.')
        simplelogin.configure(state, args.simplelogin)
        storage.save(state)
        return 0
    run = {
        'setup': lambda: commands.do_setup(state, args.mail, args.remember), 'brokers': lambda: commands.do_import(state), 'chase': lambda: commands.do_chase(state), 'status': lambda: prompts.show(tracker.status(state)), 'more': lambda: commands.do_more(state),
        'add': lambda: print('Added ' + roster.add_broker(state, args.name, args.email, args.website)),
        'letters': lambda: commands.do_letters(state, args.limit, args.match, args.everything), 'apps': lambda: commands.do_apps(state, args.text, args.off, args.on), 'find': lambda: commands.do_find(state, args.text), 'list': lambda: commands.do_list(state, args.text, args.page, args.hide, args.theirs), 'skip': lambda: commands.do_skip(state, args.text, args.undo),
        'business': lambda: commands.do_business(state, args.switch), 'noid': lambda: commands.do_noid(state, args.ref), 'checkform': lambda: commands.do_checkform(state, args.ref, args.url), 'send': lambda: commands.do_send(state, args.limit), 'forms': lambda: commands.do_forms(state, args.limit, args.match),
        'formproblem': lambda: commands.do_form_problem(state, args.ref, args.reason),
        'sent': lambda: print('Marked as sent: ' + (', '.join(tracker.record_sent(state, args.refs)) or 'nothing')), 'reply': lambda: commands.do_reply(state, args.ref, args.file), 'auto': lambda: commands.do_auto(state, args.limit, args.send, args.inbox), 'inbox': lambda: commands.do_inbox(state),
        'teach': lambda: print('Learned. Rules you taught it: ' + str(replies.teach(state, args.kind, args.phrase)['rules_you_taught']) + '. Run "share" to give them to everyone.'),
        'share': lambda: print('\n'.join(replies.share(state)) or 'Nothing taught yet.'),
    }
    return (commands.attempt(run[args.command]), storage.save(state))[0]
