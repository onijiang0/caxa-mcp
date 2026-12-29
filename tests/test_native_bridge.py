"""A real local pipe fixture verifies transport, not CAXA or its SDK."""
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import pywintypes
import win32api
import win32file
import win32pipe
import win32security
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from caxa_mcp import native


class NativeHostTests(unittest.TestCase):
    def test_another_host_version_is_rejected_before_any_pipe_exchange(self):
        with (
            patch.object(native, 'CAXAController') as controller,
            patch.object(native.Path, 'is_file', return_value=True),
            patch.object(native.win32api, 'GetFileVersionInfo', return_value={'FileVersionMS': 20 << 16}),
            patch.object(native, '_exchange') as exchange,
        ):
            controller.return_value.caxa_path = r'C:\CAXA\other\Bin\CDRAFT_M.exe'
            status = native.caxa_native_status()
            self.assertEqual(status['state'], 'unsupported_host_version')
            self.assertFalse(status['plugin_connected'])
            controller.return_value.matching_processes.assert_not_called()
            exchange.assert_not_called()

    def test_caxa_2025_and_2027_hosts_are_accepted(self):
        for major in (25, 27):
            with (
                self.subTest(major=major),
                patch.object(native, 'CAXAController') as controller,
                patch.object(native.Path, 'is_file', return_value=True),
                patch.object(native.win32api, 'GetFileVersionInfo', return_value={'FileVersionMS': major << 16}),
            ):
                controller.return_value.caxa_path = rf'C:\CAXA\20{major}\Bin\CDRAFT_M.exe'
                controller.return_value.matching_processes.return_value = ([], False)
                host = native._host()
                self.assertEqual(host['state'], 'host_not_running')
                self.assertEqual(host['file_major_version'], major)


class BridgeTests(unittest.TestCase):
    def test_real_windows_pipe_restricted_logon_and_utf8_open_receipt(self):
        pid, key = os.getpid(), uuid4().hex
        path = Path(r'C:\Test\带 空格的图.exb')
        name = rf'\\.\pipe\caxa-mcp-crx-v2-{pid}'
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), 8)
        try:
            sid = next(sid for sid, flags in win32security.GetTokenInformation(token, win32security.TokenGroups)
                       if flags & 0xC0000000 == 0xC0000000)
        finally:
            token.Close()
        sa = pywintypes.SECURITY_ATTRIBUTES()
        sddl = 'D:P(A;;0x00100083;;;' + win32security.ConvertSidToStringSid(sid) + ')'
        sa.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(sddl, 1)
        pipe = win32pipe.CreateNamedPipe(name, 0x80003, 4 | 2 | 8 | 1, 1, 16384, 256, 100, sa)
        seen, errors = [], []
        finished = threading.Event()

        def peer():
            try:
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline and not finished.is_set():
                    try:
                        win32pipe.ConnectNamedPipe(pipe, None)
                        break
                    except pywintypes.error as e:
                        if e.winerror == 535:
                            break
                        if e.winerror != 536:
                            raise
                    finished.wait(.01)
                while time.monotonic() < deadline and not finished.is_set():
                    if win32pipe.PeekNamedPipe(pipe, 0)[1]:
                        _, data = win32file.ReadFile(pipe, 128)
                        seen.append(data)
                        body = {'request_id': key, 'protocol': 2, 'pid': pid, 'state': 'opened',
                                'document_path': str(path), 'already_open': False}
                        win32file.WriteFile(pipe, json.dumps(body).encode())
                        return
                    finished.wait(.01)
            except Exception as e:
                errors.append(e)

        thread = threading.Thread(target=peer, daemon=True)
        thread.start()
        try:
            result = native._submit({'pid': pid, 'state': 'host_found'}, key, 'open', path)
            self.assertEqual(result['state'], 'opened')
            self.assertEqual(result['document_path'], str(path))
            self.assertEqual(seen, [f'["open","{key}"]\n{path}'.encode('utf-8')])
        finally:
            finished.set()
            thread.join(timeout=2)
            pipe.Close()
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)

    def setUp(self):
        self.key = uuid4().hex
        self.host = patch.object(native, '_host', return_value={'pid':777, 'state':'host_found', 'host_running':True, 'plugin_connected':False})
        self.host.start()
        self.addCleanup(self.host.stop)

    def test_missing_plugin_does_not_claim_ready(self):
        with patch.object(native, '_exchange', side_effect=native.PipeFailure('plugin_not_connected')):
            result = native.caxa_native_status()
            self.assertTrue(result['host_running'])
            self.assertFalse(result['plugin_connected'])
            self.assertEqual(result['state'], 'plugin_not_connected')

    def test_lost_receipt_does_not_resubmit(self):
        for attempted, state in [(False, 'not_started'), (True, 'outcome_unknown')]:
            with patch.object(native, '_exchange', side_effect=native.PipeFailure('receipt_unavailable', attempted)) as exchange:
                result = native.caxa_native_query(self.key)
                self.assertEqual(result['state'],state)
                self.assertEqual(result['request_id'],self.key)
                exchange.assert_called_once_with(777, 'query', self.key)

    def test_timeout_only_cancels_if_still_queued(self):
        with patch.object(native, '_exchange', side_effect=[{'state':'queued'}, {'state':'running'}]) as x, patch.object(native.time,'monotonic',side_effect=[1,14]):
            self.assertEqual(native.caxa_native_query(self.key)['state'], 'running')
            self.assertEqual([a.args[1] for a in x.call_args_list], ['query','cancel_queued'])

    def test_evicted_receipt_never_claims_nothing_happened(self):
        with patch.object(native, '_exchange', side_effect=[{'state':'queued'}, {'state':'unknown_request', 'request_id':self.key}]) as x, patch.object(native.time, 'sleep'):
            self.assertEqual(native.caxa_native_query(self.key)['state'], 'outcome_unknown')
            self.assertEqual([a.args[1] for a in x.call_args_list], ['query','status'])

    def test_invalid_input_is_rejected_before_contact(self):
        with patch.object(native, '_exchange') as x:
            with self.assertRaises(ValueError):
                native.caxa_native_query('../bad')
            x.assert_not_called()


class OpenControlTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / '工作 图.exb'
        self.path.touch()
        self.ready = {'state': 'ready', 'host_running': True, 'pid': 777,
                      'capabilities': ['query_current_circles', 'open_exb'], 'plugin_version': '0.5'}

    def test_missing_or_old_crx_or_ambiguous_host_does_not_attempt_open(self):
        for status, reason in [
            ({'state': 'host_not_unique_or_unverified'}, 'host_not_unique_or_unverified'),
            ({'state': 'plugin_not_connected'}, 'plugin_not_connected'),
            ({**self.ready, 'capabilities': ['query_current_circles']}, 'plugin_update_required'),
        ]:
            with (self.subTest(reason=reason), patch.object(native, 'caxa_native_status', return_value=status),
                  patch.object(native, '_submit') as submit):
                result = native.open_exb(str(self.path))
                self.assertFalse(result['success'])
                self.assertEqual(result['error'], reason)
                self.assertIsNone(result['opened_file'])
                submit.assert_not_called()

    def test_open_receipt_requires_actual_full_path_and_preserves_unknown_outcome(self):
        other = self.path.parent / 'other' / self.path.name
        other.parent.mkdir()
        other.touch()
        for receipt, state in [
            ({'state': 'opened', 'document_path': str(other), 'already_open': False}, 'failed'),
            ({'state': 'outcome_unknown', 'request_id': 'pending'}, 'outcome_unknown'),
            ({'state': 'opened', 'document_path': str(self.path), 'already_open': False}, 'opened'),
        ]:
            with (self.subTest(state=state), patch.object(native, 'caxa_native_status', return_value=self.ready),
                  patch.object(native, '_submit', return_value=receipt) as submit):
                result = native.open_exb(str(self.path))
                self.assertEqual(result['state'], state)
                self.assertEqual(result['success'], state == 'opened')
                self.assertEqual(result['opened_file'], str(self.path) if result['success'] else None)
                submit.assert_called_once()
                self.assertEqual(submit.call_args.args[2:], ('open', self.path))
                if state == 'outcome_unknown':
                    self.assertEqual(result['request_id'], 'pending')

    def test_query_refuses_wrong_drawing_or_page_without_returning_its_circles(self):
        receipt = {'state': 'queried', 'document_path': str(self.path), 'space_name': 'Paper1', 'circles': []}
        other = self.path.with_name('other.exb')
        other.touch()
        with patch.object(native, '_host'), patch.object(native, '_submit', return_value=receipt):
            match = native.caxa_native_query(expected_path=str(self.path), expected_space='Paper1')
            self.assertEqual(match, receipt)
            wrong_page = native.caxa_native_query(expected_path=str(self.path), expected_space='Paper2')
            wrong_path = native.caxa_native_query(expected_path=str(other))
            self.assertEqual(wrong_page['reason'], 'drawing_space_mismatch')
            self.assertEqual(wrong_path['reason'], 'different_or_unsaved_document')
            for result in (wrong_page, wrong_path):
                self.assertNotIn('circles', result)

class CircleVerificationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = (Path(temp.name) / '测试图.exb').resolve()
        self.path.write_bytes(b'original snapshot')
        self.space_id = -7
        self.baseline = {
            'revision': native.exb_workflow._revision(self.path.read_bytes()),
            'circle_edit_coverage': True,
            'spaces': [{'name': 'Paper1', 'space_id': self.space_id}],
            'circles': {'match_count': 2, 'next_offset': None, 'items': [
                {'center': (20, 30, 0), 'diameter': 20}, {'center': (5, 10, 0), 'diameter': 12},
            ]},
        }
        self.receipt = {'state': 'queried', 'document_path': str(self.path), 'space_name': 'Paper1',
                        'truncated': False, 'request_id': uuid4().hex, 'circles': [
                            {'center': [5, 10, 0], 'radius': 6},
                            {'center': [20, 30, 0], 'radius': 10.00000001},
                        ]}
        self.inspect = self.start_patch(native.exb_workflow, 'inspect_exb', return_value=self.baseline)
        self.query = self.start_patch(native, 'caxa_native_query', return_value=self.receipt)
        self.start_patch(native.exb_workflow, '_read_bytes', side_effect=Path.read_bytes)

    def start_patch(self, target, name, **kwargs):
        patcher = patch.object(target, name, **kwargs)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def run_verifier(self):
        return native.verify_current_circles(str(self.path), self.space_id)

    def test_matches_all_circles_in_any_order(self):
        result = self.run_verifier()
        self.assertEqual(result['state'], 'circles_verified')
        self.assertEqual(result['circle_count'], 2)
        self.inspect.assert_called_once_with(str(self.path), space_id=self.space_id, limit=64)
        self.query.assert_called_once_with()

    def test_host_does_not_verify_wrong_drawing_space_or_geometry(self):
        different_dir = self.path.parent / 'other'
        different_dir.mkdir()
        same_name = different_dir / self.path.name
        same_name.write_bytes(self.path.read_bytes())
        for delta, reason in [
            ({'document_path': str(same_name)}, 'different_or_unsaved_document'),
            ({'space_name': 'Paper2'}, 'drawing_space_mismatch'),
            ({'truncated': True}, 'native_query_incomplete'),
            ({'circles': self.receipt['circles'][:1]}, 'circle_count_mismatch'),
            ({'circles': [self.receipt['circles'][0]] * 2}, 'circle_geometry_mismatch'),
            ({'circles': [self.receipt['circles'][0], {'center': [20, 30], 'radius': 10}]}, 'invalid_circle_receipt'),
        ]:
            with self.subTest(reason=reason):
                self.query.return_value = {**self.receipt, **delta}
                result = self.run_verifier()
                self.assertEqual(result['state'], 'not_verified')
                self.assertEqual(result['reason'], reason)

    def test_disk_baseline_must_not_change_during_native_query(self):
        def changed_while_reading():
            self.path.write_bytes(b'changed snapshot')
            return self.receipt

        self.query.side_effect = changed_while_reading
        self.assertEqual(self.run_verifier()['reason'], 'exb_baseline_changed')

    def test_incomplete_disk_reader_does_not_request_native_query(self):
        self.baseline['circle_edit_coverage'] = False
        self.assertEqual(self.run_verifier()['reason'], 'exb_baseline_incomplete')
        self.query.assert_not_called()

    def test_unloaded_plugin_returns_actionable_failure(self):
        self.query.return_value = {'state': 'not_started', 'reason': 'plugin_not_connected'}
        result = self.run_verifier()
        self.assertEqual((result['state'], result['reason']), ('not_verified', 'plugin_not_connected'))


class NativeStdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_server_only_exposes_read_only_native_tools(self):
        transport = StdioServerParameters(command=sys.executable, args=['-B', '-m', 'caxa_mcp.native'],
                                          cwd=Path(__file__).resolve().parents[1])
        async with stdio_client(transport) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                self.assertEqual({tool.name for tool in (await session.list_tools()).tools},
                                 {'caxa_native_status', 'caxa_native_query', 'caxa_native_verify_circles'})
