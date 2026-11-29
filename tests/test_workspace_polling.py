"""Compact reads keep the legacy API and all durable recovery evidence intact."""
import json
import unittest
from unittest.mock import patch
from tests import test_workspace_sessions as fixtures
from easyread.workspaces import model_catalog, session_cli as cli


class WorkspacePollingTest(unittest.TestCase):
    setUp = fixtures.WorkspaceSessionsTest.setUp

    def fixture(self):
        with patch.object(model_catalog, 'listing', return_value={'models': [], 'default': ''}):
            record = self.sessions.create(self.pid, {'engine': 'pi'})['session']
        sid = record['id']
        self.sessions._commit(self.pid, lambda data: data['sessions'][sid].update(
            pending_inputs=[{'id': str(i), 'kind': 'send', 'status': 'delivered', 'message': 'x' * 2000} for i in range(64)],
            pending_requests=[{'id': 'question', 'generation': 'g', 'kind': 'pi_ui', 'method': 'input', 'expired': False}]))
        return sid, self.sessions.get(self.pid, sid)['cursor']

    def test_compact_list_and_idle_updates_omit_redundant_bodies_only_when_opted_in(self):
        sid, cursor = self.fixture()
        with patch.object(self.sessions, 'capabilities', return_value={'engines': {e: {} for e in cli.ENGINES}}), \
                patch.object(cli, 'engine_status', side_effect=lambda e, t: {'id': e, 'capabilities': {}}):
            legacy = self.sessions.listing(self.pid)
            compact = self.sessions.listing(self.pid, compact=True)
        self.assertEqual(len(legacy['sessions'][0]['pending_inputs']), 64)
        self.assertNotIn('pending_inputs', compact['sessions'][0])
        self.assertEqual(compact['sessions'][0]['pending_count'], 1)
        self.assertLess(len(json.dumps(compact)), len(json.dumps(legacy)) / 20)
        full = self.sessions.updates(self.pid, sid, cursor)
        reduced = self.sessions.updates(self.pid, sid, cursor, compact=True)
        self.assertEqual(len(full['session']['pending_inputs']), 64)
        self.assertEqual(len(full['pending_requests']), 1)
        self.assertTrue(reduced['unchanged'])
        self.assertNotIn('pending_requests', reduced)
        self.assertLess(len(json.dumps(reduced)), 500)
        self.assertEqual(self.sessions.get(self.pid, sid)['session']['pending_inputs'], full['session']['pending_inputs'])

    def test_state_only_changes_and_cursor_reset_return_full_metadata(self):
        sid, cursor = self.fixture()
        self.sessions._commit(self.pid, lambda data: data['sessions'][sid]['pending_requests'][0].update(expired=True))
        changed = self.sessions.updates(self.pid, sid, cursor, compact=True)
        self.assertNotIn('unchanged', changed)
        self.assertTrue(changed['pending_requests'][0]['expired'])
        self.assertGreater(changed['next_cursor'], cursor)
        reset = self.sessions.updates(self.pid, sid, changed['next_cursor'] + 1, compact=True)
        self.assertTrue(reset['reset']); self.assertNotIn('unchanged', reset)
        with self.assertRaises(cli.SessionError): self.sessions.updates(self.pid, sid, -1, compact=True)

    def test_live_terminal_ownership_is_reported_without_a_journal_change(self):
        sid, cursor = self.fixture()
        before = self.sessions.updates(self.pid, sid, cursor, compact=True)
        self.assertFalse(before['session']['terminal_open'])
        self.sessions.terminals.active[self.pid, sid] = '/test-terminal'
        during = self.sessions.updates(self.pid, sid, cursor, compact=True)
        self.assertTrue(during['session']['terminal_open'])
        self.assertEqual(during['next_cursor'], cursor)
        self.sessions.terminals.close_scope(self.pid, sid)
        self.assertFalse(self.sessions.updates(self.pid, sid, cursor, compact=True)['session']['terminal_open'])

    def test_contradictory_cursor_page_requires_reload_instead_of_discarding_events(self):
        from easyread.workspaces.session_store import Journal
        sid, cursor = self.fixture()
        for next_cursor in (cursor, cursor + 1):
            page = {'messages': [], 'events': [{'seq': next_cursor, 'kind': 'notice'}],
                    'next_cursor': next_cursor, 'has_more': False}
            with patch.object(Journal, 'updates', return_value=page):
                result = self.sessions.updates(self.pid, sid, cursor, compact=True)
            self.assertTrue(result['reset'])
            self.assertNotIn('unchanged', result)
            self.assertEqual(result['events'], page['events'])
            self.assertIn('session', result)

    def test_release_flag_requires_matching_durable_generation(self):
        sid, _ = self.fixture()
        for generation, released, expected in [('', '', False), ('g', '', False), ('new', 'old', False), ('g', 'g', True)]:
            self.sessions._commit(self.pid, lambda data: data['sessions'][sid].update(
                generation=generation, runtime_released_generation=released))
            public = self.sessions.get(self.pid, sid)['session']
            self.assertEqual(public['runtime_release_confirmed'], expected)
            self.assertNotIn('runtime_released_generation', public)
