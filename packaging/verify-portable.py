"""Acceptance test for a locally built, trusted Windows portable ZIP. No host edits."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
import tomllib
from zipfile import ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


async def verify(args, tmp):
    root = tmp / 'CAXA-MCP-Portable'
    with ZipFile(args.archive) as z:
        seen = set()
        for item in z.infolist():
            p = PureWindowsPath(item.filename)
            check(not p.anchor and p.parts[0] == root.name and '..' not in p.parts and ':' not in item.filename
                  and p not in seen, f'Bad archive path: {p}')
            seen.add(p)
            if item.filename == 'CAXA-MCP-Portable/runtime/Lib/site-packages/certifi/cacert.pem':
                check(b'PRIVATE KEY' not in z.read(item), 'Unexpected private key')
                continue
            check(p.suffix.lower() not in {'.exb','.dxf','.dwg','.xlsx','.log','.bak','.pyc','.pem','.key'}
                  and p.name.lower() not in {'.env','config.toml','direct_url.json'}, f'Unexpected file: {p}')
        z.extractall(tmp)
    info = dict(line.split(': ', 1) for line in (root/'BUILD-INFO.txt').read_text('ascii').splitlines())
    check(info['Server commit'].startswith(args.commit), info)
    crx = sha(root/'crx/CaxaNativeControl.crx')
    check(crx == info['CRX SHA256'].lower() == sha(args.crx), 'CRX mismatch')
    working = tmp / '另一 工作目录'
    working.mkdir()
    env = {key:os.environ[key] for key in ('SystemRoot','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','PATH','CAXA_REPORT_NODE') if key in os.environ}
    def cli(*options):
        r = subprocess.run([str(root/'run-app.cmd'),*options],cwd=working,env=env,capture_output=True,timeout=60)
        check(r.returncode == 0 or (options == ('--check',) and r.returncode == 1), r.stderr[-600:])
        return r.stdout.decode('utf-8').strip()
    codex = tomllib.loads(cli('--config','codex'))['mcp_servers']['caxa']
    generic = json.loads(cli('--config','generic'))['mcpServers']['caxa']
    check(codex == generic and Path(codex['command']) == root/'runtime/python.exe'
          and Path(codex['args'][-1]) == root/'server.py', codex)
    host = json.loads(cli('--check'))
    check('installed' in host, host)
    print('Launcher OK:',cli('--version'), 'installed:', host['installed'], 'CRX:', crx, flush=True)
    endpoint = StdioServerParameters(command=codex['command'],args=codex['args'],env={**env,**codex.get('env',{})},cwd=str(working))
    with TemporaryFile(mode='w+',encoding='utf-8') as logs:
        async with stdio_client(endpoint,errlog=logs) as (read,write), ClientSession(read,write) as session:
            handshake = await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            check(len(names) == args.tools and {'caxa_resize_native_circles','caxa_edit_bom_rows','caxa_import_bom_excel','caxa_replace_frame_template',
                  'caxa_apply_title_template','caxa_replace_notes','caxa_transform_profile','caxa_inspect_papers',
                  'caxa_review_pdf','caxa_publish_plot_set','caxa_compare_usage','caxa_search_projects',
                  'caxa_audit_project','caxa_check_profile','caxa_batch_convert_exb_version'} <= names, sorted(names))
            async def call(name, **kw):
                r = await session.call_tool(name,kw)
                check(not r.isError, str(r.content)[:700])
                data = r.structuredContent or json.loads(r.content[0].text)
                return data['result'] if set(data) == {'result'} else data
            status = await call('caxa_status')
            print('stdio tools:',len(names),'CRX state:',status['crx']['state'],flush=True)
            if 'service' in host:
                check(handshake.serverInfo.version == info['Service version'] == host['service']['version'],info)
                check(host['service']['manifest_consistent'] and Path(host['service']['directory'])==root,host)
                check(status['service']==host['service'] and status['service']['tool_count']==len(names),status)
            check(status['service']['expected_crx']=='1.5' and status['plot_pdf']['available'], status['plot_pdf'])
            check(Path(status['plot_pdf']['executable'])==root/'runtime/python.exe',status['plot_pdf'])
            check((root/'examples/engineering-rules.json').is_file(), 'Missing rule example')
            sample_pdf = working/'校验样本.pdf'
            subprocess.run([codex['command'],'-I','-B','-c',
                'import sys;from reportlab.pdfgen.canvas import Canvas;c=Canvas(sys.argv[1]);c.rect(20,20,500,700);c.save()',
                str(sample_pdf)],check=True,cwd=working,env=env,timeout=25)
            audit=await call('caxa_review_pdf',file_path=str(sample_pdf),compare_path=str(sample_pdf))
            check(audit['pages'][0]['mode']=='overlay' and not audit['pages'][0]['difference_box'],audit)
            print('Bundled PDF: render + overlay OK',flush=True)
            a,b = working/'法兰.dxf', working/'四孔改径.dxf'
            drawing = await call('caxa_generate_flange_dxf',output_path=str(a),part_no='TEST-01',material='45钢')
            check(drawing['status']=='saved_and_verified',drawing)
            before = sha(a)
            preview = await call('caxa_preview_hole_resize',file_path=str(a),window=[[0,0],[420,297]],old_diameter=10,new_diameter=12)
            edit = await call('caxa_apply_hole_resize',preview_id=preview['preview_id'],output_path=str(b))
            after = await call('caxa_inspect_dxf',file_path=str(b),diameter=12)
            check(edit['status']=='geometry_verified' and after['circles']['match_count']==4 and before==sha(a),edit)
            print('DXF: four holes 10 -> 12, source unchanged',flush=True)
            pic,hm = working/'图纸 副本.exb',working/'装配图.exb'
            shutil.copyfile(args.samples/'Mng/Pic8.exb',pic)
            shutil.copyfile(args.samples/'S00-000/HM-00.exb',hm)
            original = sha(pic),sha(hm)
            circles = await call('caxa_inspect_exb',file_path=str(pic))
            bom = await call('caxa_read_bom',file_path=str(hm))
            check(circles['circles']['match_count']==41 and bom['state']=='bom_read' and bom['rows']['count']==8,bom)
            hits=await call('caxa_search_projects',folders=[str(working)],query='HM-00')
            check(hits['count']>0 and hits['file_count']==2,hits)
            print('Offline project lookup:',hits['count'],'hits',flush=True)
            print('EXB circles:',circles['circles']['match_count'],'BOM rows:',len(bom['rows']['items']),flush=True)
            if 'caxa_review_exb' in names:
                pages = await call('caxa_list_exb_pages',file_path=str(pic))
                check(pages['pages']['items'][0]['direct_entities']['Circle']==41,pages)
                dims = await call('caxa_review_exb',file_path=str(pic),diameter=118)
                check(dims['annotations']['count']==1 and not dims['association_verified'],dims)
                labels = await call('caxa_review_exb',file_path=str(hm))
                check(labels['serial_review']['callout_count']==8 and not labels['serial_review']['issue_count'],labels)
                diff = await call('caxa_compare_exb',before_path=str(pic),after_path=str(pic))
                check(not diff['changes']['count'] and not diff['full_drawing_verified'],diff)
                response = await session.call_tool('caxa_preview_exb',dict(file_path=str(pic),
                    highlight_ids=[120,121],file_revision=pages['file_revision']))
                check(not response.isError and response.content[-1].type=='image' and
                      response.structuredContent['highlighted']==[120,121],str(response.content)[:250])
                print('Review: 1 diameter note, 8 labels, comparison and MCP image verified',flush=True)
            if 'caxa_analyze_assembly' in names:
                assembly = working/'整机 样图'
                assembly.mkdir()
                for src in (args.samples/'S00-000').glob('*.exb'):
                    shutil.copyfile(src,assembly/src.name)
                tree=await call('caxa_analyze_assembly',folder_path=str(assembly),root_number='HM-00',
                                machines=2,where_used='HM-00-02-0201')
                check(tree['state']=='assembly_partial' and tree['file_count']==18 and
                      tree['known_leaf_totals']['count']==8 and tree['excluded_branches']==10 and
                      tree['references']['items'][0]['path']==['HM-00.exb','HM-00-02.exb'],tree)
                print('Assembly: 18 files, 8 known groups, 10 excluded branches, reverse reference OK',flush=True)
            if args.excel:
                xlsx=working/'明细统计.xlsx'
                report = await call('caxa_export_bom_excel',file_path=str(hm),output_path=str(xlsx))
                check(report.get('published') and xlsx.is_file(),report)
                with ZipFile(xlsx) as z:
                    check(z.testzip() is None and 'xl/workbook.xml' in z.namelist(),'bad workbook')
                print('Excel:',report['state'],xlsx.stat().st_size,flush=True)
            check(original==(sha(pic),sha(hm)),'EXB sample changed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('--samples',type=Path,required=True)
    default_crx = Path('build/native-2025-candidate/CaxaNativeControl.crx')
    if not default_crx.is_file():
        default_crx = Path('build/native-2027-candidate/CaxaNativeControl.crx')
    parser.add_argument('--crx',type=Path,default=default_crx)
    parser.add_argument('--tools',type=int,required=True)
    parser.add_argument('--commit',required=True)
    parser.add_argument('--excel',action='store_true')
    args=parser.parse_args()
    with TemporaryDirectory(prefix='图板 解压验收 ') as folder:
        asyncio.run(verify(args,Path(folder)))
    print('Verified:',args.archive.name,sha(args.archive))
