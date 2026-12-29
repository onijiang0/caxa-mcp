"""Read-only installation, dependency and actual CRX capability checks."""
import importlib.metadata
import os
import platform
from pathlib import Path
import sys
import winreg

from . import __version__, delivery, plot_pdf, reports


def _info_component():
    # Registration is not a licence check. Never activate COM on a status request.
    try:
        clsid = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r'CAXAInfo.EBInfo\CLSID')
        dll = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, rf'CLSID\{clsid}\InprocServer32')
        found = Path(dll.strip('"')).is_file()
    except OSError:
        found = False
    return {'registered_server_found': found, 'open_verified': False, 'enabled': False}


def _packages():
    versions = {}
    for package in ('mcp', 'ezdxf', 'ezexb', 'pywin32', 'pillow'):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def status(host, crx, names):
    root = Path(__file__).resolve().parents[1]
    manifest = root / 'BUILD-INFO.txt'
    build = {}
    if manifest.is_file() and manifest.stat().st_size < 4096:
        build = dict(line.split(': ', 1) for line in manifest.read_text('ascii',errors='replace').splitlines() if ': ' in line)
    service = {'version': __version__, 'tool_count': len(names), 'directory': str(root),
               'executable': sys.executable, 'python': platform.python_version(),
               'build_commit': build.get('Server commit'), 'expected_crx': '1.5',
               'manifest_consistent': (build.get('Service version') == __version__ and
                                       build.get('MCP tools') == str(len(names))) if build else None}
    packages = _packages()
    try:
        excel = {'runtime_found': True, 'executable': str(reports._node())}
    except RuntimeError:
        excel = {'runtime_found': False, 'reason': '缺少工作簿组件，请检查 CAXA_REPORT_NODE。'}
    pdf = dict(font_found=(Path(os.environ.get('SystemRoot', '')) / 'Fonts/msyh.ttc').is_file(),
               runtime_found=False, export_verified=False)
    try:
        pdf.update(executable=str(delivery._pdf_python()), runtime_found=True)
    except ValueError:
        pdf['reason'] = '请检查 CAXA_REPORT_PYTHON 和本机 PDF 组件。'
    actions = {}
    def add(action, *requirements, reader=True):
        reason = None
        if reader and not packages['ezexb']:
            reason = '缺少 ezexb 读取组件。'
        elif requirements:
            if not crx.get('plugin_connected') or crx.get('state') != 'ready':
                reason = {'host_not_running':'请先启动电子图板 2025 / 2027。', 'plugin_not_connected':'请加载随包 CRX。',
                          'installation_not_found':'未找到电子图板，请检查 CAXA_PATH。',
                          'host_not_unique_or_unverified':'未能唯一确认目标图板。',
                          'unsupported_host_version':'原生功能需要电子图板 2025 x64 或 2027 x64。'}.get(crx['state'],crx['state'])
            elif not set(requirements).issubset(crx.get('capabilities', [])):
                reason = '当前插件未声明所需能力，请检查 CRX 版本。'
        actions[action] = {'available': reason is None, 'reason': reason}
    add('offline_dxf', reader=False)
    add('offline_exb')
    add('search_projects')
    add('audit_project')
    add('compare_usage')
    add('inspect_papers','inspect_pages_copy')
    add('apply_title_template','replace_title_copy','inspect_title_copy','fill_copy')
    add('convert_exb_version','convert_version_copy','conversion_page_inventory',reader=False)
    add('replace_notes','inspect_text_copy','edit_text_copy')
    add('check_profile','inspect_profile_copy')
    add('transform_profile','inspect_profile_copy','transform_copy','profile_xy_guard')
    add('open_exb', 'open_exb', reader=False)
    add('read_saved_sheet', 'inspect_copy')
    add('fill_title', 'inspect_copy', 'fill_copy')
    add('edit_bom', 'inspect_copy', 'edit_bom_copy')
    add('clear_fields', 'inspect_copy', 'fill_copy', 'explicit_clear')
    add('clear_bom', 'inspect_copy', 'edit_bom_copy', 'explicit_clear')
    add('edit_bom_code', 'inspect_copy', 'edit_bom_copy', 'inspect_design_copy', 'audit_links_copy')
    add('renumber_drawing_set', 'inspect_copy', 'fill_copy', 'edit_bom_copy', 'inspect_design_copy', 'audit_links_copy')
    add('edit_rows', 'inspect_design_copy', 'audit_links_copy', 'edit_rows_copy')
    add('create_native_exb', 'draw_copy')
    add('draft_annotations', 'draw_copy', 'draft_annotations')
    add('read_native_profile', 'inspect_profile_copy')
    add('resize_circles', 'inspect_design_copy', 'resize_circles_copy')
    add('batch_print_pdf', 'inspect_paper_copy', 'plot_pdf_copy', 'plot_original_guard', 'plot_recovery_v2')
    plot = plot_pdf.runtime_status()
    if actions['batch_print_pdf']['available'] and not plot['available']:
        actions['batch_print_pdf'] = plot
    actions['review_pdf'] = dict(plot)
    add('publish_plot_set','plot_original_guard','inspect_paper_copy','plot_pdf_copy','plot_recovery_v2')
    if actions['publish_plot_set']['available'] and not plot['available']:
        actions['publish_plot_set']=plot
    add('replace_frame', 'inspect_design_copy', 'replace_frame_copy')
    actions['offline_bom_excel'] = {'available': excel['runtime_found'] and actions['offline_exb']['available'],
                                    'reason': excel.get('reason') or actions['offline_exb']['reason']}
    return {**host, 'service': service, 'crx': crx, 'packages': packages, 'excel': excel, 'profile_pdf': pdf, 'plot_pdf': plot,
            'information_component': _info_component(), 'actions': actions,
            'scope': '仅检查运行环境及已连接插件声明的能力，不代表图纸通过校验或 Excel、PDF 已实际导出。'}
