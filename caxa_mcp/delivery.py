"""Bind a drawing directory, title policy, optional 2D proofs and index into one publication."""
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import stat
import sys
import subprocess
from tempfile import TemporaryDirectory
from typing import Literal

import ezdxf
from ezdxf import units
from pydantic import StrictBool

from . import batch, drawing_set, engineering, exb_workflow as exb, native_drawing, native_parts, reports, templates

_BOOK = '轮廓合订.pdf'


def _manifest_bytes(root):
    path = root / 'changes.json'
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Use the original series manifest, not a link.')
    with path.open('rb') as stream:
        data = stream.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError('Series manifest exceeds 2 MiB.')
    return data


def _series(root, inventory):
    # New EXBs may be unreadable offline. Regenerate from the checked series parameters, never from filenames.
    raw = _manifest_bytes(root)
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or manifest.get('operation') != 'native_part_series':
        raise ValueError('Use changes.json from caxa_generate_part_series.')
    records = manifest.get('drawings')
    if not isinstance(records, list) or not 1 <= len(records) == len(inventory) <= 32:
        raise ValueError('Expected one complete 1–32 file series.')
    profiles = {}
    for row in records:
        if (not isinstance(row, dict) or row.get('reopened_by_crx') is not True
                or 'source_revision' not in row or row['source_revision'] is not None
                or not isinstance(row.get('output_name'), str) or row['output_name'] in profiles
                or not isinstance(row.get('part_type'), str) or not isinstance(row.get('params'), dict)):
            raise ValueError('Only unique, verified series outputs made without a template are supported.')
        items = native_parts._profile(row['part_type'], row['params'], row.get('origin'))
        _, expected = native_drawing._encode(items, True)
        if len(expected) != row.get('entity_count') or not native_drawing._equal(expected, row.get('changes')):
            raise ValueError('Series parameters and recorded entities disagree.')
        profiles[row['output_name']] = (row.get('output_revision'), [native_drawing._profile_entity(e) for e in expected])
    if set(profiles) != {str(p.relative_to(root)) for p in inventory}:
        raise ValueError('The series is incomplete or its filenames changed.')
    return exb._revision(raw), profiles


def _point(p):
    if (not isinstance(p, (list, tuple)) or len(p) != 3 or p[2] != 0
            or any(type(v) not in (int, float) or not -1e6 <= v <= 1e6 for v in p)):
        raise ValueError('Only finite XY profiles at Z=0 are supported.')
    return p


def _profile(entities, pdf):
    if not 1 <= len(entities) <= 64:
        raise ValueError('Require 1–64 planar profile objects.')
    points = []
    for e in entities:
        if e['type'] == 'line':
            p, q = _point(e['start']), _point(e['end'])
            if math.dist(p, q) < 1e-6:
                raise ValueError('Degenerate profile line.')
            points.extend((p, q))
        elif e['type'] in ('circle', 'arc'):
            x, y, z = _point(e['center'])
            r = native_drawing._number(e['radius'])
            if r < 1e-6:
                raise ValueError('Invalid radius.')
            a, sweep = 0, 360
            if e['type'] == 'arc':
                a = native_drawing._number(e.get('start_angle'))
                sweep = native_drawing._number(e.get('sweep_angle'))
                if not 0 <= a < 360 or not 0 < sweep < 360:
                    raise ValueError('Invalid arc sweep.')
            angles = [a, a+sweep] + [t for t in range(0, 360, 90) if (t-a) % 360 <= sweep]
            points.extend(_point([x+r*math.cos(math.radians(t)), y+r*math.sin(math.radians(t)), z]) for t in angles)
        else:
            raise ValueError('Profile export accepts only plain lines, circles and arcs. No silent omissions.')
    xs, ys = zip(*(p[:2] for p in points))
    bounds = [min(xs), min(ys), max(xs), max(ys)]
    page = None
    if pdf:
        for w, h in [(297, 210), (210, 297), (420, 297), (297, 420)]:
            if bounds[2]-bounds[0] <= w-30 and bounds[3]-bounds[1] <= h-47:
                page = [w, h]
                break
        if page is None:
            raise ValueError('Profile does not fit the A4/A3 proof at 1:1. No automatic reduction.')
    return dict(entities=entities, bounds=bounds, page_mm=page)


def _dxf(entities):
    doc = ezdxf.new('R2010', units=units.MM)
    space = doc.modelspace()
    for e in entities:
        if e['type'] == 'line':
            space.add_line(e['start'], e['end'])
        elif e['type'] == 'circle':
            space.add_circle(e['center'], e['radius'])
        elif e['type'] == 'arc':
            space.add_arc(e['center'], e['radius'], e['start_angle'], (e['start_angle']+e['sweep_angle']) % 360)
        else:
            raise ValueError('Unsupported DXF profile object.')
    text = io.StringIO()
    doc.write(text)
    saved = text.getvalue()
    reopened = ezdxf.read(io.StringIO(saved))
    actual = list(reopened.modelspace())
    if reopened.units != units.MM or len(actual) != len(entities):
        raise ValueError('Wrong DXF object count or units.')
    for e, obj in zip(entities, actual):
        if obj.dxftype() != e['type'].upper():
            raise ValueError('Wrong DXF entity type.')
        a = obj.dxf
        if e['type'] == 'line':
            ok = math.dist(e['start'], a.start) < 1e-7 and math.dist(e['end'], a.end) < 1e-7
        else:
            ok = math.dist(e['center'], a.center) < 1e-7 and abs(e['radius']-a.radius) < 1e-7
            if e['type'] == 'arc':
                ok = (ok and abs(math.remainder(a.start_angle-e['start_angle'], 360)) < 1e-7
                      and abs((a.end_angle-a.start_angle) % 360-e['sweep_angle']) < 1e-7)
        if not ok:
            raise ValueError('DXF profile geometry changed on readback.')
    return saved.encode('utf8')


def _pdf_python():
    explicit = os.environ.get('CAXA_REPORT_PYTHON')
    if explicit:
        path = Path(explicit)
    else:
        default = Path.home() / '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
        if (Path(__file__).resolve().parents[1]/'BUILD-INFO.txt').is_file():
            path = Path(sys.executable)
        elif default.is_file():
            path = default
        elif importlib.util.find_spec('reportlab') and importlib.util.find_spec('pypdf'):
            path = Path(sys.executable)
        else:
            path = default
    if not path.is_absolute() or path.suffix.lower() != '.exe' or not path.is_file():
        raise ValueError('Set CAXA_REPORT_PYTHON to a local Python with reportlab and pypdf.')
    return path


def _pdfs(items, formats):
    cmd = [str(_pdf_python()), '-I', '-B', '-X', 'utf8', str(Path(__file__).with_name('profile_pdf.py'))]
    data = json.dumps(dict(items=items, formats=formats), allow_nan=False).encode()
    with TemporaryDirectory(prefix='caxa-proof-') as tmp:
        try:
            result = subprocess.run(cmd, input=data, cwd=tmp, capture_output=True, timeout=120,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Profile proof export timed out.') from exc
        if result.returncode:
            errors = result.stderr.decode('utf8', 'replace').strip().splitlines()
            raise ValueError('PDF proof export failed: ' + (errors[-1][:250] if errors else 'no output'))
        files = {}
        if 'pdf' in formats:
            for i, item in enumerate(items):
                files[item['name']+'.pdf'] = (Path(tmp) / f'{i}.pdf').read_bytes()
        if 'pdf_book' in formats:
            files[_BOOK] = (Path(tmp) / 'book.pdf').read_bytes()
        return files


def _catalog(rows):
    data = []
    for i, r in enumerate(rows, 1):
        notes = [drawing_set._LABELS[k] + (f' ×{n}' if n > 1 else '') for k, n in r['issue_counts'].items()]
        if r.get('note'):
            notes.append(r['note'])
        data.append([i, r['file'], r['output_name'], r.get('number', ''), r.get('name', ''), r.get('material', ''),
                     r.get('space_name', ''), '；'.join(notes), '；'.join(r['proofs']), r.get('book_page'), r['source_revision']])
    table = dict(name='图纸目录', rows=data, headers=[
        '序号', '原相对路径', '交付文件', '图号', '名称', '材料', '图页', '复核提示', '轮廓附件', '合订页码', 'EXB SHA-256'])
    with TemporaryDirectory(prefix='caxa-catalog-') as tmp:
        path = Path(tmp) / 'index.xlsx'
        reports._excel(json.dumps({'tabs': [table]}, ensure_ascii=False).encode('utf8'), path, tmp)
        return path.read_bytes()


def _check_profile(read, expected):
    if read['has_sheet_content']:
        raise ValueError('Cannot convert a title, frame, callouts or BOM rows into a bare profile.')
    actual = read['entities']
    if len(actual) != len(expected):
        raise ValueError('Native and series entity counts disagree.')
    for a, e in zip(actual, expected):
        if a.keys() != e.keys() or not all(native_drawing._equal(v, a[k]) for k, v in e.items()):
            raise ValueError('The native profile does not match the series geometry.')


def caxa_prepare_delivery(folder_path: str, output_folder: str,
                          source: Literal['offline', 'native_file', 'series'] = 'offline', recursive: StrictBool = False,
                          naming: Literal['original', 'number', 'number_name'] = 'original',
                          required_fields: list[Literal['number', 'name', 'material']] | None = None,
                          expected_template_id: str | None = None, block_issues: list[str] | None = None,
                          include_catalog: StrictBool = True,
                          profile_formats: list[Literal['dxf', 'pdf', 'pdf_book']] | None = None,
                          profile_units: Literal['mm'] | None = None, preview_id: str | None = None,
                          expected_title_fields: dict[str, str] | None = None,
                          expected_frame_fields: dict[str, str] | None = None,
                          root_number: str | None = None, rules_path: str | None = None) -> dict:
    """Preview a NEW folder of byte-identical EXBs, 图纸目录.xlsx and changes.json. Repeat with preview_id.

    root_number 可仅提取一套装配及其可确认下级，缺件或循环拦截；rules_path 指定企业规则 JSON，有错误不交付。
    Single-page saved drawings only. No UI edits, printing, overwrites or partial publication. Optional
    expected_template_id, required title fields (number implies unique), block_issues from check_drawing_set.
    expected_title_fields / expected_frame_fields 必须与原字段逐格一致；空字符串要求字段存在且为空，无法核实则不交付。
    For DXF/PDF profile proofs use a complete unmodified 1–32 file generate_part_series folder without
    template, its changes.json and explicit profile_units='mm'. native_file rechecks geometry with CRX 1.1.
    series regenerates from recorded parameters OFFLINE; checks file hashes, not native EXB contents or
    title fields. pdf_book creates one indexed PDF in catalog order. Only plain XY contours, 1:1 A4/A3
    PDF. Not full-sheet conversion or a CAXA plot.
    """
    root, output = batch._folders(folder_path, output_folder)
    enterprise = engineering._policy(rules_path)
    if (source == 'series' or profile_formats) and (root_number is not None or enterprise):
        raise ValueError('装配提取或企业审图不能使用轮廓重建模式。')
    formats = sorted(set(profile_formats or []))
    required = sorted(set(required_fields or []))
    rules = drawing_set._field_rules(expected_title_fields, expected_frame_fields)
    blockers = sorted(set(block_issues or []))
    if not rules and set(blockers) & drawing_set.FIELD_ERRORS.keys():
        raise ValueError('字段核对需要指定 expected_title_fields 或 expected_frame_fields。')
    if not set(formats) <= {'dxf', 'pdf', 'pdf_book'} or not set(required) <= {'number', 'name', 'material'}:
        raise ValueError('Unsupported delivery format or title field.')
    if set(blockers) - (drawing_set._LABELS.keys() - {'matched', 'external', 'standard'}):
        raise ValueError('Use issue codes from caxa_check_drawing_set.')
    if source not in ('offline', 'native_file', 'series') or naming not in ('original', 'number', 'number_name'):
        raise ValueError('Unsupported source or naming policy.')
    if formats and (source == 'offline' or profile_units != 'mm' or recursive):
        raise ValueError('Use a single series folder, explicit mm and source series or native_file.')
    if source == 'series':
        if not formats or naming != 'original' or required or expected_template_id is not None or blockers or rules:
            raise ValueError('Offline series proofs cannot check title fields, templates, names or BOM issues.')
        inventory = drawing_set._inventory(root, False)
        if len(inventory) > 32:
            raise ValueError('Select at most 32 profiles for proof export.')
        drawings = [dict(file=p.name, revision=exb._revision(exb._read_bytes(p)), flags=[],
                         note='依据系列参数重绘，已核对原件摘要，未读取原生图页') for p in inventory]
        scan = dict(inventory=inventory, drawings=drawings, snapshots={}, issues=[],
                    revision=exb._revision(json.dumps(drawings, sort_keys=True).encode()))
    else:
        scan = drawing_set._scan(root, recursive, source, keep_sheets=True, field_rules=rules)
        if not scan['scan_complete']:
            return scan
    scope, audit = None, None
    if root_number is not None:
        scope, unresolved = engineering.assembly_order(scan, root_number, enterprise)
        if unresolved:
            return dict(state='delivery_blocked',published=False,reason='unresolved_assembly',issues=unresolved,
                        confirmed_files=scope)
    if enterprise:
        audit = engineering.audit(scan,enterprise,source,scope)
        if audit['counts'].get('error'):
            return dict(state='delivery_blocked',published=False,reason='audit_errors',audit=audit)
    series_revision, series = None, {}
    if formats:
        try:
            series_revision, series = _series(root, scan['inventory'])
        except (OSError, ValueError, RecursionError) as exc:
            return dict(state='delivery_blocked', published=False, reason='invalid_series', detail=str(exc)[:300])
    issues = {d['file']: {} for d in scan['drawings']}
    field_problems = {}
    for issue in scan['issues']:
        if issue['issue'] in drawing_set.FIELD_ERRORS:
            field_problems.setdefault(issue['file'], []).append(issue['detail'])
        counts = issues[issue['file']]
        code = issue['issue']
        counts[code] = counts.get(code, 0) + 1
    rows, jobs, profiles, used = [], {}, [], {}
    selected = {d['file']:(p,d) for p,d in zip(scan['inventory'],scan['drawings'])}
    for name in scope or selected:
        path,drawing = selected[name]
        row = dict(drawing, changes=[], proofs=[], blocked=[], issue_counts=issues[name])
        row['source_revision'] = row.pop('revision', None)
        rows.append(row)
        if source != 'series':
            sheet = scan['snapshots'].get(name)
            if sheet is None or not row['source_revision']:
                row['blocked'].append('unreadable_or_multipage')
                continue
            schema, _ = templates.describe(sheet)
            row['template_id'] = templates.template_id(schema)
            if expected_template_id is not None and row['template_id'] != expected_template_id:
                row['blocked'].append('template_mismatch')
            if required and 'ambiguous_title' in row['flags']:
                row['blocked'].append('ambiguous_title')
            row['blocked'].extend('missing_'+f for f in required if not row.get(f))
            if 'number' in required and 'duplicate_number' in row['flags']:
                row['blocked'].append('duplicate_number')
            if name in field_problems:
                row['field_problems'] = field_problems[name]
                row['blocked'].extend(sorted(drawing_set.FIELD_ERRORS.keys() & issues[name].keys()))
            row['blocked'].extend(k for k in blockers if k in issues[name] and k not in row['blocked'])
        try:
            target = batch._filename(path.name, drawing, 'ambiguous_title' in row['flags'], naming)
            row['output_name'] = target
            key = target.casefold()
            if key in used:
                if 'duplicate_output' not in used[key]['blocked']:
                    used[key]['blocked'].append('duplicate_output')
                row['blocked'].append('duplicate_output')
            used[key] = row
            jobs[name] = (path, None, None)
            if formats and not row['blocked']:
                digest, entities = series[name]
                if digest != row['source_revision']:
                    raise ValueError('EXB no longer matches the series manifest.')
                if source == 'native_file':
                    read = native_drawing.caxa_inspect_native_profile(str(path), digest)
                    if read.get('state') != 'profile_read':
                        return {**read, 'file': name, 'published': False, 'phase': 'profile_read'}
                    _check_profile(read, entities)
                    entities = read['entities']
                profile = _profile(entities, 'pdf' in formats or 'pdf_book' in formats)
                profile['name'] = Path(target).stem
                profiles.append(profile)
                row.update(entity_count=len(entities), page_mm=profile['page_mm'], bounds=profile['bounds'])
                row['proofs'] = [profile['name']+'.'+fmt for fmt in formats if fmt != 'pdf_book']
                if 'pdf_book' in formats:
                    if _BOOK in row['proofs']:
                        raise ValueError('Name conflicts with the combined PDF. Rename the series item.')
                    row['proofs'].append(_BOOK)
                    row['book_page'] = len(rows)
        except ValueError as exc:
            row['blocked'].append(str(exc)[:300])
    policy = dict(source=source, recursive=recursive, naming=naming, required_fields=required,
                  expected_template_id=expected_template_id, block_issues=blockers, include_catalog=include_catalog,
                  profile_formats=formats, profile_units=profile_units, series_revision=series_revision)
    if enterprise:
        policy.update(audit=audit, rules=enterprise.model_dump())
    if scope:
        policy.update(root_number=root_number, assembly_order=scope)
    if rules:
        policy['expected_fields'] = rules
    plan = dict(operation='delivery', folder_path=str(root), output_folder=str(output), **policy,
                revision=scan['revision'], drawings=rows, file_count=len(rows), issue_count=len(scan['issues']))
    if any(row['blocked'] for row in rows):
        return dict(state='delivery_blocked', published=False, **plan)
    key = exb._revision(json.dumps(plan, sort_keys=True, allow_nan=False).encode())

    def unchanged():
        if enterprise and enterprise!=engineering._policy(rules_path):
            raise ValueError('审图规则已改变。')
        if output.parent.resolve(strict=True) != output.parent:
            raise ValueError('Output directory changed.')
        drawing_set._unchanged(root, recursive, scan, verify_content=True)
        if formats and exb._revision(_manifest_bytes(root)) != series_revision:
            raise ValueError('Series manifest changed. Preview again.')

    unchanged()
    if preview_id is None:
        return dict(state='preview', preview_id=key, published=False, **plan)
    if preview_id != key:
        raise ValueError('Drawing set, policy or destination changed. Preview again.')
    attachments = {}
    if 'dxf' in formats:
        for item in profiles:
            attachments[item['name']+'.dxf'] = _dxf(item['entities'])
    if 'pdf' in formats or 'pdf_book' in formats:
        attachments.update(_pdfs(profiles, formats))
    if include_catalog:
        attachments['图纸目录.xlsx'] = _catalog(rows)
    report = dict(operation='delivery', source_revision=scan['revision'], **policy,
                  attachments={name: exb._revision(data) for name, data in attachments.items()})
    failure = batch._publish_set(output, rows, jobs, unchanged, report=report, attachments=attachments)
    if failure:
        return failure
    return dict(state='delivery_verified', published=True, attachments=report['attachments'], **plan)
