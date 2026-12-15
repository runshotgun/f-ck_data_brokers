"""The MCP server: what an AI can do, and what it cannot do without the person."""

import json
import os
from pathlib import Path
from unittest import mock

from fuck_data_brokers import clock, inbound, mcp_server, storage, tracker

from .support import FdbCase


class McpTests(FdbCase):
    def test_an_ai_cannot_send_without_the_persons_app_password(self):
        self.person()
        tracker.prepare(self.state, 1)
        storage.save(self.state)
        result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_send', 'arguments': {}}})['result']
        self.assertTrue(result['isError'])
        self.assertIn('only the person can create', result['content'][0]['text'])
        self.assertEqual({r['state'] for r in storage.load()['requests'].values()}, {'draft'})

    def test_an_ai_can_run_the_whole_thing_over_mcp(self):
        def rpc(method, params=None, ident=1):
            return mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': ident, 'method': method, **({'params': params} if params else {})})

        def call(tool, **args):
            result = rpc('tools/call', {'name': tool, 'arguments': args})['result']
            return result['isError'], result['content'][0]['text']

        hello = rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '0'}})['result']
        self.assertEqual(hello['protocolVersion'], '2025-06-18')
        self.assertEqual(hello['serverInfo']['name'], 'fuck_data_brokers')
        self.assertIsNone(mcp_server.mcp_reply({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        tools = rpc('tools/list')['result']['tools']
        self.assertEqual([t['name'] for t in tools], [t[0] for t in mcp_server.TOOLS])
        for tool in tools:
            self.assertEqual(tool['inputSchema']['type'], 'object')
        self.assertEqual(rpc('nope')['error']['code'], -32601)
        failed, text = call('fdb_write_letters')
        self.assertTrue(failed)
        self.assertIn('setup', text)
        failed, _ = call('fdb_setup', name='Avery Exampleton', email='avery@example.com', place='canada_other')
        self.assertFalse(failed)
        failed, _ = call('fdb_add_broker', name='Example Broker', email='privacy@broker.example.com')
        self.assertFalse(failed)
        failed, text = call('fdb_write_letters')
        letters = json.loads(text)
        self.assertEqual(letters['written'], 1)
        self.assertTrue(Path(letters['send_page']).exists())
        ref = letters['letters'][0]['ref']
        self.assertEqual(json.loads(call('fdb_mark_sent', refs='all')[1])['marked_sent'], [ref])
        failed, text = call('fdb_read_reply', ref=ref, text='We are unable to process your request.')
        self.assertFalse(failed)
        self.assertEqual(json.loads(text)['kind'], 'refused')
        self.assertEqual(json.loads(call('fdb_status')[1])['requests'], 1)
        self.assertTrue(call('fdb_read_reply', ref='req-nope', text='x')[0])

    def test_an_ai_can_read_the_mailbox_over_mcp_only_with_the_persons_app_password(self):
        def call(tool, **args):
            result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}})['result']
            return result['isError'], result['content'][0]['text']

        self.assertIn('fdb_check_inbox', [tool[0] for tool in mcp_server.TOOLS])
        request = self.sent_request('california')
        storage.save(self.state)
        looked = []

        def fake_inbox(state, password=None, connect=None, missing=None):
            looked.append(password)
            state['read'] = ['<one@example.com>']
            state['unshown'] = [{'ref': request['ref'], 'broker': 'Example Broker 1', 'kind': 'wants_id', 'meaning': 'They want ID.', 'answer': {'subject': 'Re: x', 'body': 'No.'}},
                    {'ref': request['ref'], 'broker': 'Example Broker 1', 'kind': 'stranger', 'meaning': 'Someone else wrote.', 'answer': None}]

        with mock.patch.object(inbound, 'inbox', fake_inbox):
            failed, text = call('fdb_check_inbox')
            self.assertTrue(failed, 'without the person\'s app password the mailbox is not touched')
            self.assertIn('FDB_SMTP_PASS', text)
            self.assertEqual(looked, [])
            os.environ['FDB_SMTP_PASS'] = 'app-password-for-test'
            self.addCleanup(os.environ.pop, 'FDB_SMTP_PASS', None)
            failed, text = call('fdb_check_inbox')
        self.assertFalse(failed)
        result = json.loads(text)
        self.assertEqual(looked, [None], 'the password comes from the environment, never from the AI')
        self.assertEqual(result['new_replies'], 2)
        self.assertEqual([item['kind'] for item in result['replies']], ['wants_id', 'stranger'])
        self.assertTrue(Path(result['send_page']).exists(), 'an answer was written, so the send page is offered')
        self.assertIn('not sent', result['next'])
        self.assertEqual(storage.load()['read'], ['<one@example.com>'], 'what was read is remembered, so nothing is read twice')
        self.assertNotIn('app-password-for-test', json.dumps(storage.load()))
        with mock.patch.object(tracker, 'routine', lambda state, limit=20, send=False, read=False: {'read': read, 'send': send}):
            self.assertEqual(json.loads(call('fdb_routine', read_inbox='yes')[1]), {'read': True, 'send': False}, 'the routine reads when asked and still never sends')
            self.assertEqual(json.loads(call('fdb_routine')[1]), {'read': False, 'send': False})

    def test_mcp_mark_sent_all_records_queued_follow_up_mail_and_drafts(self):
        request = self.sent_request('california')
        ref = request['ref']
        draft = tracker.prepare(self.state, 1)[0]
        self.state['brokers']['form-a'] = {'name': 'Alpha Forms Inc', 'email': '', 'website': 'https://form-a.example.com'}
        form_req = tracker.prepare_forms(self.state, 1)[0]
        request['due_at'] = clock.now() - 1
        tracker.chase(self.state)
        storage.save(self.state)
        result = mcp_server.mcp_reply({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'fdb_mark_sent', 'arguments': {'refs': 'all'}}})['result']
        self.assertFalse(result['isError'])
        marked = json.loads(result['content'][0]['text'])['marked_sent']
        self.assertEqual(marked, [draft['ref'], ref + ' (reminder)'])
        after = storage.load()
        self.assertEqual(after['mail'], [])
        self.assertEqual(after['requests'][draft['ref']]['state'], 'sent')
        self.assertEqual(after['requests'][form_req['ref']]['state'], 'draft')
        self.assertTrue(any('Reminder sent.' in entry for entry in after['requests'][ref]['log']))
