"""Exercise a private exe copy; retain actionable diagnostics on any failure."""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]
from nee_client import VERSION_LABEL

def validate_window(report,old_root):
    if not report.get('frozen') or not report.get('root') or report['root']==old_root:
        raise RuntimeError('Restart reused the old onefile temporary directory')
    expected='Nee Light Chain — '+VERSION_LABEL
    if report.get('tabs')!=3 or report.get('renderer')!='PySide6.QtWidgets' or not report.get('icon') or report.get('title')!=expected:
        raise RuntimeError('Restart did not create the actual Client window: '+str(report)+' (expected title: '+expected+')')

def diagnostics(root):
    parts=["Diagnostics kept at: "+str(root)]
    for name in ('probe-error.json','probe-helper.json','runtime/update-result.json'):
        try:parts.append(name+': '+(root/name).read_text('utf-8-sig')[-2000:])
        except OSError:pass
    try:
        context=json.loads((root/'probe-helper.json').read_text('utf-8'))
        log=Path(context['log'])
        parts.append('PowerShell log: '+str(log))
        parts.append(log.read_bytes()[-8000:].decode('utf-8-sig',errors='replace'))
    except (OSError,ValueError,KeyError):pass
    return '\n'.join(parts)

def main():
    root=Path(tempfile.mkdtemp(prefix='nee frozen restart 日本 '))
    try:
        target=root/'nee_light_cc.exe'
        shutil.copy2(Path(sys.argv[1]).resolve(),target)
        # Exercise the windowed CLI and Unicode output path without opening a wallet.
        resource_file=root/'公開リソース 確認.json'
        probe=subprocess.run([str(target),'--resource-help','--output',str(resource_file)],timeout=45)
        usage=json.loads(resource_file.read_text(encoding='utf-8'))
        if probe.returncode or usage['state']!='HELP' or '--resource-read' not in usage['usage']:
            raise RuntimeError('Frozen resource command failed')
        capture=subprocess.run([str(target),'--resource-help'],timeout=45,capture_output=True)
        if capture.returncode or json.loads(capture.stdout)['state']!='HELP':
            raise RuntimeError('Frozen resource stdout check failed')
        denied=subprocess.run([str(target),'--resource-status'],timeout=45,capture_output=True)
        if denied.returncode!=1 or json.loads(denied.stdout).get('error')!='LINK_KEY_REQUIRED':
            raise RuntimeError('Frozen resource permission check failed')
        pretty=subprocess.run([str(target),'--resource-help','--pretty'],timeout=45,capture_output=True)
        if pretty.returncode or pretty.stdout.count(b'\n') < 2 or json.loads(pretty.stdout)!=usage:
            raise RuntimeError('Frozen pretty JSON does not match default JSON')
        missing=subprocess.run([str(target),'--resource-read','33','--text'],timeout=45,capture_output=True)
        if missing.returncode!=1 or missing.stdout or json.loads(missing.stderr).get('error')!='LINK_KEY_REQUIRED':
            raise RuntimeError('Frozen text command failed to separate diagnostics')
        saved=Path('output')/'nee-sample.json'
        sample=subprocess.run([str(target),'--resource-help','--output',str(saved)],cwd=root,timeout=45,capture_output=True)
        if sample.returncode or json.loads((root/saved).read_bytes())!=usage or (root/saved.name).exists():
            raise RuntimeError('Frozen sample output directory check failed')
        print('Built onefile resource CLI check: OK')
        initial=subprocess.run([str(target),'--update-restart-probe',str(root)],timeout=45,capture_output=True)
        if initial.returncode:
            raise RuntimeError('Update helper startup failed (exit '+str(initial.returncode)+').')
        result=root/'runtime/update-result.json'
        deadline=time.monotonic()+330
        value={};previous=None
        while time.monotonic()<deadline:
            try:value=json.loads(result.read_text('utf-8-sig'))
            except (OSError,ValueError):pass
            if value.get('code')!=previous:
                previous=value.get('code');print('Frozen update check: '+str(previous),flush=True)
            if value.get('status') in ('succeeded','failed'):break
            time.sleep(.1)
        if value.get('status')!='succeeded':raise RuntimeError('Frozen restart failed: '+str(value))
        report=json.loads((root/'restarted.json').read_text('utf-8'))
        validate_window(report,(root/'old-root.txt').read_text('utf-8'))
        print('Built onefile update/restart/GUI check: OK')
    except Exception as error:
        raise RuntimeError(str(error)+'\n'+diagnostics(root)) from error
    else:shutil.rmtree(root,ignore_errors=True)
    return 0

if __name__=='__main__':raise SystemExit(main())
