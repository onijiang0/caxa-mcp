"""CAXA 2025 / 2027 CRX document opening and inspection, without a desktop fallback."""
import json
import math
from pathlib import Path
import sys
import time
from uuid import UUID, uuid4

import pywintypes
import win32api
import win32file
import win32pipe
from mcp.server.fastmcp import FastMCP

from . import exb_workflow
from .caxa_controller import CAXAController

mcp = FastMCP("caxa-native")
_ZERO = "0" * 32
SUPPORTED_HOST_MAJOR_VERSIONS = (25, 27)


def _key(value):
    key = UUID(value)
    if key.version != 4:
        raise ValueError("request_id must be a UUIDv4")
    return key.hex


def _host():
    controller = CAXAController()
    path = Path(controller.caxa_path)
    installed = path.is_file() and path.name.lower() == 'cdraft_m.exe'
    base = dict(installed=installed, host_running=False, plugin_connected=False, executable=str(path))
    if not installed:
        return {**base, 'state': 'installation_not_found'}
    try:
        major = win32api.GetFileVersionInfo(str(path), '\\')['FileVersionMS'] >> 16
    except pywintypes.error:
        return {**base, 'state': 'host_version_unverified'}
    if major not in SUPPORTED_HOST_MAJOR_VERSIONS:
        return {**base, 'state': 'unsupported_host_version', 'file_major_version': major}
    pids, unverified = controller.matching_processes()
    if unverified or len(pids) > 1:
        return {**base, 'state': 'host_not_unique_or_unverified', 'host_running': bool(pids) or None, 'file_major_version': major}
    return {**base, 'host_running': bool(pids), 'pid': pids[0] if pids else None,
            'file_major_version': major, 'state': 'host_found' if pids else 'host_not_running'}


class PipeFailure(Exception):
    def __init__(self, state, attempted=False):
        self.state, self.attempted = state, attempted
        super().__init__(state)


def _exchange(pid, op, key, timeout=1.0, *, path: Path | None = None, fields: str | None = None):
    data = json.dumps([op, key], separators=(',', ':')).encode('ascii')
    if path is not None:
        data += b'\n' + str(path).encode('utf-8')
    if fields is not None:
        data += b'\n' + fields.encode('utf-8')
    if len(data) > 4096:
        raise PipeFailure('field_payload_too_long' if fields is not None else 'exb_path_too_long')
    name = rf'\\.\pipe\caxa-mcp-crx-v2-{pid}'
    deadline = time.monotonic() + timeout
    while True:
        try:
            # Explicit data rights; identification-only SQOS. Do not grant pipe-instance creation.
            h = win32file.CreateFile(name, 0x100083, 0, None, 3, 0x110000, None)
            break
        except pywintypes.error as e:
            if e.winerror == 231 and time.monotonic() < deadline:
                time.sleep(.025)
                continue
            raise PipeFailure({2:'plugin_not_connected', 231:'pipe_busy', 5:'pipe_access_denied'}.get(e.winerror, 'pipe_open_failed')) from e
    attempted = False
    try:
        if win32pipe.GetNamedPipeServerProcessId(h) != pid:
            raise PipeFailure('wrong_pipe_owner')
        attempted = True
        win32file.WriteFile(h, data)
        while time.monotonic() < deadline:
            _, available, _ = win32pipe.PeekNamedPipe(h, 0)
            if available:
                if available > 262144:
                    raise ValueError('reply too large')
                _, raw = win32file.ReadFile(h, available)
                reply = json.loads(raw)
                if not isinstance(reply, dict) or reply.get('protocol') != 2 or reply.get('pid') != pid or reply.get('request_id') != key or not isinstance(reply.get('state'), str):
                    raise ValueError('invalid receipt')
                return reply
            time.sleep(.015)
        raise PipeFailure('receipt_timeout', attempted)
    except (pywintypes.error, ValueError, UnicodeError) as e:
        raise PipeFailure('receipt_unavailable', attempted) from e
    finally:
        h.Close()


@mcp.tool()
def caxa_native_status(request_id: str | None = None) -> dict:
    """Check the real CAXA process, CRX connection, or the receipt for a specific request."""
    key = _key(request_id) if request_id else _ZERO
    host = _host()
    if host['state'] != 'host_found':
        return host
    try:
        receipt = _exchange(host['pid'], 'status', key)
    except PipeFailure as e:
        return {**host, 'state': e.state, 'request_id': key if request_id else None}
    if request_id:
        # The host receipt is not the caller's readback or final publication decision.
        receipt['publication_verified_by_status'] = False
    return {**host, **receipt, 'plugin_connected': True}


def _submit(host: dict, key: str, op: str, path: Path | None = None, *, fields: str | None = None) -> dict:
    if host['state'] != 'host_found':
        return {**host, 'request_id': key, 'execution': 'not_started'}
    pid = host['pid']
    try:
        if fields is not None:
            receipt = _exchange(pid, op, key, fields=fields)
        else:
            receipt = _exchange(pid, op, key, path=path) if path is not None else _exchange(pid, op, key)
    except PipeFailure as e:
        return {'state': 'outcome_unknown' if e.attempted else 'not_started', 'reason': e.state, 'request_id': key, 'pid': pid}
    printing = op == 'plot_pdf_copy'
    accepted = False
    deadline = time.monotonic() + (55 if printing else 12)
    while receipt['state'] in ('queued', 'running') and time.monotonic() < deadline:
        if printing and not accepted and receipt.get('pdf_owner'):
            from . import plot_picker
            folder = Path(win32api.GetTempPath()).resolve(strict=True) / ('caxa-sheet-' + key)
            try:
                accepted = plot_picker.accept(pid, receipt['pdf_owner'], folder / f'plot-{key}.exb',
                                              folder / 'saved' / 'result.pdf', expected_child=receipt.get('pdf_child'))
            except (pywintypes.error, OSError, ValueError) as exc:
                return {'state': 'outcome_unknown', 'reason': 'pdf_picker_unverified', 'detail': str(exc)[:240],
                        'request_id': key, 'pid': pid}
        time.sleep(.12)
        try:
            receipt = _exchange(pid, 'status', key)
        except PipeFailure:
            continue  # Poll the same request; never enqueue a duplicate.
    if receipt['state'] in ('queued', 'running'):
        try:
            receipt = _exchange(pid, 'cancel_queued', key)
        except PipeFailure:
            return {'state':'outcome_unknown', 'request_id':key, 'pid':pid}
    if (receipt['state'] == 'unknown_request' or
            (printing and (receipt['state'] in ('queued', 'running') or (receipt['state'] == 'sheet_read' and not accepted)))):
        return {**receipt, 'state': 'outcome_unknown'}
    return receipt


def _same_path(actual, expected: Path) -> bool:
    if not isinstance(actual, str) or not actual:
        return False
    try:
        path = Path(actual)
        return path.is_absolute() and str(path.resolve(strict=True)) == str(expected)
    except (OSError, RuntimeError, ValueError):
        return False


@mcp.tool()
def caxa_native_query(
    request_id: str | None = None, expected_path: str | None = None, expected_space: str | None = None,
) -> dict:
    """Read up to 64 independent circles on the active CAXA page via CRX, without switching or editing it.

    Supply expected_path (existing file) and/or expected_space to reject results from another drawing or page.
    Use caxa_native_status with request_id to check a pending receipt without submitting again.
    """
    key = _key(request_id) if request_id is not None else uuid4().hex
    target = Path(expected_path).expanduser().resolve(strict=True) if expected_path is not None else None
    receipt = _submit(_host(), key, 'query')
    if receipt['state'] == 'queried':
        reason = None
        if target is not None and not _same_path(receipt.get('document_path'), target):
            reason = 'different_or_unsaved_document'
        elif expected_space is not None and receipt.get('space_name') != expected_space:
            reason = 'drawing_space_mismatch'
        if reason is not None:
            return {**{k: v for k, v in receipt.items() if k != 'circles'}, 'state': 'not_verified', 'reason': reason}
    return receipt


def read_sheet(file_path: str, expected_space: str | None = None) -> dict:
    """Request a single in-memory sheet snapshot without activating or editing a document."""
    path = exb_workflow._exb_path(file_path).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != '.exb':
        raise ValueError(f'Not an existing EXB file: {path}')
    status = caxa_native_status()
    if status['state'] != 'ready':
        return {**status, 'execution': 'not_started'}
    if 'read_sheet' not in status.get('capabilities', []):
        return {'state': 'not_started', 'reason': 'plugin_update_required', 'plugin_version': status.get('plugin_version')}
    receipt = _submit({**status, 'state': 'host_found'}, uuid4().hex, 'sheet', path)
    if receipt['state'] != 'sheet_read':
        return receipt
    reason = None
    if not _same_path(receipt.get('document_path'), path):
        reason = 'different_or_unsaved_document'
    elif not receipt.get('space_name') or (expected_space is not None and receipt['space_name'] != expected_space):
        reason = 'drawing_space_mismatch'
    if reason:
        return {'state': 'not_verified', 'reason': reason, 'request_id': receipt.get('request_id')}
    return receipt


def _print_marker(data):
    return Path(win32api.GetTempPath()).resolve(strict=True) / ('caxa-print-' + exb_workflow._revision(data) + '.pending')


def _print_marker_payload(pid, key, checkpointed):
    return f'{int(pid)}:{key}:{int(checkpointed)}'.encode('ascii')


def _read_print_marker(marker):
    raw = marker.read_bytes()
    if len(raw) == 32:
        return None, _key(raw.decode('ascii')), False
    try:
        pid, key, *mode = raw.decode('ascii').split(':')
        if mode not in ([], ['0'], ['1']):
            raise ValueError
        if not pid.isdigit() or not 1 <= int(pid) <= 0xFFFFFFFF or len(key) != 32:
            raise ValueError
        return int(pid), _key(key), mode == ['1']
    except (UnicodeError, ValueError):
        raise ValueError('打印回执标记异常，已停止。')


def _remove_print_marker(data, key):
    marker = _print_marker(data)
    try:
        if marker.resolve(strict=True) != marker or marker.stat().st_nlink != 1:
            raise ValueError('打印回执标记异常，已停止。')
        _, actual, _ = _read_print_marker(marker)
        if actual != key:
            raise ValueError('打印回执标记与原请求不符，已停止。')
        marker.unlink()
    except FileNotFoundError:
        return


def _print_paths(key):
    key = _key(key)
    folder = Path(win32api.GetTempPath()).resolve(strict=True) / ('caxa-sheet-' + key)
    return folder / f'plot-{key}.exb', folder / 'saved' / 'result.pdf'


def _plot_file(path, limit=128 * 1024 * 1024):
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('Unexpected plot scratch path.')
    stat = path.stat()
    if stat.st_nlink != 1 or not 0 < stat.st_size <= limit:
        raise ValueError('Unexpected plot scratch file.')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) != stat.st_size:
        raise ValueError('Plot scratch file changed.')
    return data


def read_plot_result(receipt, original):
    src, result = _print_paths(receipt['request_id'])
    if (receipt.get('state') != 'sheet_read' or not _same_path(receipt.get('document_path'), src)
            or not _same_path(receipt.get('pdf_path'), result) or receipt.get('driver') != 'EXB To PDF.drv'
            or receipt.get('restored') is not True or receipt.get('output_mode') != 'extents'
            or receipt.get('mapping') != 'fit' or _plot_file(src) != original):
        raise ValueError('原回执与图纸或打印输出不符，不重发。')
    return _plot_file(result)


def release_plot_result(key, original, pdf):
    src, result = _print_paths(key)
    folder, saved = src.parent, result.parent
    if folder.exists():
        if (folder.resolve(strict=True) != folder or set(folder.iterdir()) != {src, saved}
                or saved.resolve(strict=True) != saved or set(saved.iterdir()) != {result}
                or _plot_file(src) != original or _plot_file(result) != pdf):
            raise ValueError('原生暂存材料发生变化或出现未知文件，保留现场。')
        result.unlink()
        src.unlink()
        saved.rmdir()
        folder.rmdir()
    if _print_marker(original).exists():
        _remove_print_marker(original, key)


def plot_not_submitted(receipt):
    return (receipt.get('state') in ('bad_request', 'not_started') or
            receipt.get('state') == 'failed' and receipt.get('submitted') is False)


def pending_print(data):
    """A missing receipt or changed host cannot prove that printing did not start."""
    marker = _print_marker(data)
    try:
        if marker.resolve(strict=True) != marker or marker.stat().st_nlink != 1:
            raise ValueError('打印回执标记异常，已停止。')
        marker_pid, key, checkpointed = _read_print_marker(marker)
    except FileNotFoundError:
        return None
    receipt = caxa_native_status(key)
    matches = (receipt.get('request_id') == key and
               (marker_pid is None or receipt.get('pid') == marker_pid))
    if matches and plot_not_submitted(receipt):
        src, result = _print_paths(key)
        if not src.parent.exists():
            _remove_print_marker(data, key)
            return None
        allowed = {src, result.parent}
        if (src.parent.resolve(strict=True) == src.parent and set(src.parent.iterdir()) <= allowed
                and (not src.exists() or _plot_file(src) == data)
                and (not result.parent.exists() or result.parent.resolve(strict=True) == result.parent
                     and not list(result.parent.iterdir()))):
            src.unlink(missing_ok=True)
            if result.parent.exists():
                result.parent.rmdir()
            src.parent.rmdir()
            _remove_print_marker(data, key)
            return None
    recoverable = matches and not checkpointed and receipt.get('state') == 'sheet_read'
    return dict(state='receipt_required', request_id=key, receipt=receipt, recoverable=recoverable,
                marker=str(marker), published=False, next_action='query_original_receipt_only')


def sheet_copy(data: bytes, fields: str | None = None, *, bom: bool = False, require_clear: bool = False,
               design: str | None = None, template: bytes | None = None,
               before_plot=None, retain_plot=False) -> tuple[dict, bytes | None]:
    """Stage only bytes. Plotting opens the temporary copy; other operations stay detached."""
    status = caxa_native_status()
    if status['state'] != 'ready':
        return {**status, 'execution': 'not_started'}, None
    write_op = 'edit_bom_copy' if bom else 'fill_copy'
    op = 'inspect_copy' if fields is None else write_op
    if design is not None:
        if design not in ('inspect_title_copy', 'inspect_pages_copy', 'inspect_text_copy', 'edit_text_copy', 'replace_title_copy', 'transform_copy', 'plot_pdf_copy', 'inspect_paper_copy', 'inspect_design_copy', 'inspect_profile_copy', 'resize_circles_copy', 'replace_frame_copy', 'edit_rows_copy', 'audit_links_copy', 'draw_copy', 'convert_version_copy') or bom:
            raise ValueError('Unsupported design operation.')
        if (fields is None) != (design in ('inspect_title_copy','inspect_pages_copy','inspect_text_copy','plot_pdf_copy', 'inspect_paper_copy', 'inspect_design_copy', 'inspect_profile_copy')):
            raise ValueError('Unexpected design payload.')
        op = design
    if (template is not None) != (op in ('replace_frame_copy','replace_title_copy')):
        raise ValueError('Only title or frame replacement accepts a template.')
    capabilities = status.get('capabilities', [])
    if op=='plot_pdf_copy' and 'plot_original_guard' not in capabilities:
        return {'state':'not_started','reason':'plugin_update_required','required':'plot_original_guard','minimum_crx':'1.4'}, None
    required = {'convert_version_copy': 'conversion_page_inventory', 'transform_copy': 'profile_xy_guard',
                'inspect_title_copy': 'inspect_title_copy', 'replace_title_copy': 'inspect_title_copy',
                'plot_pdf_copy': 'plot_recovery_v2'}.get(op)
    if required and required not in capabilities:
        return {'state':'not_started','reason':'plugin_update_required','required':required,'minimum_crx':'1.5'}, None
    drafting = op == 'draw_copy' and any(line[:1] in ('D', 'O', 'S', 'X') for line in fields.split('\n')[1:])
    if fields and op in ('fill_copy', 'edit_bom_copy'):
        require_clear = any(line.startswith(('CT\t', 'CF\t', 'C\t')) for line in fields.split('\n')[1:])
    if require_clear and 'explicit_clear' not in capabilities:
        return {'state': 'not_started', 'reason': 'plugin_update_required', 'required': 'explicit_clear',
                'minimum_crx': '1.2', 'plugin_version': status.get('plugin_version')}, None
    if (op not in capabilities or (bom and write_op not in capabilities)
            or (drafting and 'draft_annotations' not in capabilities)):
        return {'state': 'not_started', 'reason': 'plugin_update_required'}, None
    if op == 'plot_pdf_copy':
        unresolved=pending_print(data)
        if unresolved:
            return unresolved,None
    key = uuid4().hex
    folder = Path(win32api.GetTempPath()).resolve(strict=True) / ('caxa-sheet-' + key)
    printing = op == 'plot_pdf_copy'
    staged = folder / (f'plot-{key}.exb' if printing else 'input.exb')
    frame = folder / ('template.chd' if op == 'replace_title_copy' else 'template.cfm')
    result = folder / 'saved' / ('result.pdf' if printing else 'result.exb')
    folder.mkdir()
    reply = None
    in_flight = False
    marker = None
    try:
        with staged.open('xb') as stream:
            stream.write(data)
        if template is not None:
            with frame.open('xb') as stream:
                stream.write(template)
        if before_plot is not None and not printing:
            raise ValueError('Only print requests accept a checkpoint.')
        if printing:
            dest = _print_marker(data)
            with dest.open('xb') as stream:
                marker = dest
                stream.write(_print_marker_payload(status['pid'], key, before_plot is not None))
            if before_plot is not None:
                before_plot(key)
        in_flight = True
        reply = _submit({**status, 'state': 'host_found'}, key, op, fields=fields)
        in_flight = reply['state'] not in ('sheet_read', 'failed', 'not_started', 'bad_request')
        if printing and reply['state'] == 'failed' and reply.get('submitted') is not False:
            in_flight = True
        if in_flight:
            return {**reply, 'request_id': key, 'published': False, 'cleanup_pending': str(folder),
                    'operation': op, 'next_action': 'query_original_receipt_only'}, None
        if reply['state'] != 'sheet_read':
            return reply, None
        # A completed native receipt still needs validation. On failure retain its evidence.
        in_flight = printing
        expected = staged if fields is None else result
        if (not _same_path(reply.pop('document_path', None), expected) or expected.stat().st_nlink != 1
                or staged.resolve(strict=True) != staged or staged.stat().st_nlink != 1
                or (template is not None and (frame.resolve(strict=True) != frame or frame.stat().st_nlink != 1
                                               or frame.read_bytes() != template))
                or exb_workflow._read_bytes(staged) != data):
            raise ValueError('Unexpected or changed CRX working copy. No output published.')
        if printing:
            pdf = read_plot_result({**reply, 'document_path': str(expected)}, data)
            # Keep both the PDF and receipt until their enclosing publication is durable.
            in_flight = retain_plot or before_plot is not None
            return {**reply, 'retained_plot': in_flight}, pdf
        return reply, exb_workflow._read_bytes(result) if fields is not None else None
    finally:
        # A timeout or interrupted client does not stop the CAXA callback. Leave its files alone.
        if not in_flight:
            # Never recursively delete a folder supplied or redirected by another process.
            try:
                if folder.resolve() != folder or result.parent.resolve() != result.parent:
                    raise OSError('Redirected CRX scratch directory')
                if result.parent.is_dir():
                    result.unlink(missing_ok=True)
                    result.parent.rmdir()
                if template is not None:
                    frame.unlink(missing_ok=True)
                staged.unlink(missing_ok=True)
                folder.rmdir()
                if marker is not None:
                    _remove_print_marker(data, key)
            except OSError:
                # A running host can still hold the staging file. Preserve its original receipt.
                if reply is None or reply.get('state') == 'sheet_read':
                    raise
                reply['cleanup_pending'] = str(folder)


def convert_exb_version(data: bytes, target_version: str) -> tuple[dict, bytes | None]:
    """Convert one saved EXB through CRX's official saveAs version overload."""
    target = str(target_version).strip()
    if target not in {"2011", "2013", "2015", "2018", "2022", "2024"}:
        raise ValueError(f"Unsupported EXB target version: {target!r}")
    return sheet_copy(data, f"VERSION\t{target}", design="convert_version_copy")


def open_exb(file_path: str) -> dict:
    """Ask the CRX document manager to open a known EXB path; never fall back to desktop input."""
    path = exb_workflow._exb_path(file_path).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != '.exb':
        raise ValueError(f'Not an existing EXB file: {path}')
    status = caxa_native_status()
    if status['state'] != 'ready':
        receipt = {**status, 'request_id': None, 'execution': 'not_started'}
    elif 'open_exb' not in status.get('capabilities', []):
        receipt = {'state': 'not_started', 'reason': 'plugin_update_required',
                   'plugin_version': status.get('plugin_version')}
    else:
        receipt = _submit({**status, 'state': 'host_found'}, uuid4().hex, 'open', path)
    if receipt['state'] == 'opened' and (not _same_path(receipt.get('document_path'), path)
                                        or type(receipt.get('already_open')) is not bool):
        receipt = {**receipt, 'state': 'failed', 'reason': 'active_document_not_confirmed'}
    success = receipt['state'] == 'opened'
    return {**receipt, 'success': success, 'backend': 'crx', 'requested_file': str(path),
            'opened_file': str(path) if success else None, 'reused_instance': bool(status.get('host_running')),
            'already_open': receipt['already_open'] if success else None,
            **({} if success else {'error': receipt.get('reason', receipt['state'])})}


@mcp.tool(name='caxa_native_verify_circles')
def verify_current_circles(file_path: str, space_id: int) -> dict:
    """Compare the active page's path, name and every independent circle with an EXB disk snapshot.

    Pass an existing EXB path and its space_id from caxa_inspect_exb. Requires the optional EXB reader.
    This does not open, switch, or save a drawing. A truncated or incomplete result does not pass.
    """
    def fail(reason, **fields):
        return {'state': 'not_verified', **fields, 'reason': reason}

    try:
        path = Path(file_path).expanduser().resolve(strict=True)
        baseline = exb_workflow.inspect_exb(str(path), space_id=space_id, limit=64)
    except (OSError, RuntimeError, ValueError) as exc:
        return fail('exb_baseline_unavailable', detail=str(exc))
    space = next(space['name'] for space in baseline['spaces'] if space['space_id'] == space_id)
    expected = baseline['circles']
    report = {'expected_path': str(path), 'expected_space': space, 'space_id': space_id,
              'disk_revision': baseline['revision'], 'expected_circle_count': expected['match_count']}
    if not baseline['circle_edit_coverage']:
        return fail('exb_baseline_incomplete', **report)
    if not expected['items'] or expected['next_offset'] is not None:
        return fail('baseline_requires_1_to_64_circles', **report)

    receipt = caxa_native_query()
    if receipt['state'] != 'queried':
        return fail(receipt.get('reason', receipt['state']), **report,
                    query_state=receipt['state'], request_id=receipt.get('request_id'))
    if 'document_path' not in receipt or 'space_name' not in receipt:
        return fail('plugin_update_required', **report)
    actual_path = receipt['document_path']
    report.update(document_path=actual_path, space_name=receipt['space_name'], request_id=receipt.get('request_id'))
    if not _same_path(actual_path, path):
        return fail('different_or_unsaved_document', **report)
    if receipt['space_name'] != space:
        return fail('drawing_space_mismatch', **report)
    if receipt.get('truncated') is not False:
        return fail('native_query_incomplete', **report)

    actual = receipt.get('circles')
    if not isinstance(actual, list):
        return fail('invalid_circle_receipt', **report)
    report['circle_count'] = len(actual)
    if len(actual) != expected['match_count']:
        return fail('circle_count_mismatch', **report)
    try:
        unmatched = [(*circle['center'], circle['radius']) for circle in actual]
        if not all(len(c) == 4 and all(type(v) in (int, float) and math.isfinite(v) for v in c)
                   and c[3] > 0 for c in unmatched):
            return fail('invalid_circle_receipt', **report)
    except (KeyError, TypeError, OverflowError):
        return fail('invalid_circle_receipt', **report)

    # Pair each circle once; CRX and the disk reader need not use the same iteration order.
    for circle in expected['items']:
        target = (*circle['center'], circle['diameter'] / 2)
        for index, candidate in enumerate(unmatched):
            if all(exb_workflow._close(a, b) for a, b in zip(target, candidate)):
                unmatched.pop(index)
                break
        else:
            return fail('circle_geometry_mismatch', **report, unmatched_disk_circle=circle)
    try:
        unchanged = exb_workflow._revision(exb_workflow._read_bytes(path)) == baseline['revision']
    except (OSError, ValueError):
        unchanged = False
    if not unchanged:
        return fail('exb_baseline_changed', **report)
    return {'state': 'circles_verified', **report}


def main():
    if sys.argv[1:] == ['--check']:
        result = caxa_native_status()
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0 if result.get('plugin_connected') else 1
    if len(sys.argv) == 4 and sys.argv[1] == '--verify-circles':
        try:
            space_id = int(sys.argv[3])
        except ValueError:
            raise SystemExit('SPACE_ID must be an integer from caxa_inspect_exb.') from None
        result = verify_current_circles(sys.argv[2], space_id)
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0 if result['state'] == 'circles_verified' else 1
    if sys.argv[1:]:
        raise SystemExit('Usage: run-native.cmd [--check | --verify-circles EXB_PATH SPACE_ID]')
    mcp.run(transport='stdio')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
