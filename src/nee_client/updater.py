"""Explicit local update ZIPs. Never extract settings, keys or Node data."""
import hashlib
import json
import os
import re
import shutil
import stat
import secrets
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from nee_core import VERSION as CORE_RELEASE
from nee_core.protocol import CoreError
from . import VERSION, BUILD
from .model import BASE

APP_ID="NeeLightChainClient"
EXE="nee_light_cc.exe"
MAX_EXE=512*1024*1024

def version_tuple(value):
    if not isinstance(value,str) or not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)",value):
        raise CoreError("UPDATE_INVALID")
    return tuple(map(int,value.split(".")))

def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def inspect_zip(path):
    from .patching import relative
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist()
        if not 2<=len(entries)<=256:raise CoreError("UPDATE_INVALID")
        names=set();files=[]
        for entry in entries:
            name=entry.filename;parts=PurePosixPath(name).parts
            if (not parts or "\\" in name or ":" in name or name.startswith("/") or
                any(p in (".","..") for p in name.rstrip('/').split('/')) or name.casefold() in names or
                stat.S_ISLNK(entry.external_attr>>16) or entry.flag_bits&1):raise CoreError("UPDATE_INVALID")
            names.add(name.casefold())
            if not entry.is_dir():files.append(entry)
        manifests=[e for e in files if PurePosixPath(e.filename).name=="update.json"]
        if len(manifests)!=1 or manifests[0].file_size>65536:raise CoreError("UPDATE_INVALID")
        manifest_name=manifests[0].filename;value=__import__('nee_core.protocol',fromlist=['decode']).decode(archive.read(manifest_name))
        if not isinstance(value,dict) or (type(value.get("schema")) is not int or value.get("schema") not in (1,2)) or value.get("app")!=APP_ID:raise CoreError("UPDATE_INVALID")
        version_tuple(value.get("version"));version_tuple(value.get("core_release"))
        if type(value.get("build")) is not int or value["build"]<1:raise CoreError("UPDATE_INVALID")
        if (version_tuple(value["version"]),value["build"])<(version_tuple(VERSION),BUILD):raise CoreError("UPDATE_OLDER")
        listed=value.get("files")
        if not isinstance(listed,dict) or EXE not in listed or len(listed)>128:raise CoreError("UPDATE_INVALID")
        if value['schema']==1 and set(listed)!={EXE}:raise CoreError("UPDATE_INVALID")
        prefix=manifest_name[:-len("update.json")];expected={manifest_name}
        total=0;targets=set()
        for name,item in listed.items():
            if name!=EXE:
                rel=relative(name).as_posix().casefold()
                if rel in targets or rel in ('installed-patches.json',EXE.casefold()):raise CoreError("UPDATE_INVALID")
                targets.add(rel)
            if (not isinstance(item,dict) or set(item)!={'size','sha256'} or type(item.get('size')) is not int or
                not (2 if name==EXE else 0)<=item['size']<=MAX_EXE or
                not isinstance(item.get('sha256'),str) or not re.fullmatch('[0-9a-f]{64}',item['sha256'])):raise CoreError('UPDATE_INVALID')
            arcname=prefix+name;expected.add(arcname)
            try:info=archive.getinfo(arcname)
            except KeyError:raise CoreError('UPDATE_INVALID') from None
            total+=info.file_size
            if info.file_size!=item['size'] or total>MAX_EXE:raise CoreError('UPDATE_INVALID')
            digest=hashlib.sha256()
            with archive.open(info) as stream:
                if name==EXE:
                    head=stream.read(2)
                    if head!=b'MZ':raise CoreError('UPDATE_INVALID')
                    digest.update(head)
                for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
            if digest.hexdigest()!=item['sha256']:raise CoreError('UPDATE_HASH_MISMATCH')
        if {e.filename for e in files}!=expected:raise CoreError('UPDATE_INVALID')
        for entry in entries:
            if entry.is_dir():
                directory=entry.filename.rstrip('/')+'/'
                if not directory.startswith(prefix+'patch/') or not any(n.startswith(directory) for n in expected):raise CoreError('UPDATE_INVALID')
        # A file cannot be both a destination and an ancestor of another file.
        if any(any('/'.join(x.split('/')[:i]) in targets for i in range(1,len(x.split('/')))) for x in targets):raise CoreError('UPDATE_INVALID')
        return value,prefix+EXE

def make_zip(exe,destination,patch_dir=None):
    from .patching import relative
    exe=Path(exe)
    with exe.open('rb') as stream:
        if exe.name!=EXE or stream.read(2)!=b'MZ':raise CoreError('UPDATE_INVALID')
    paths={EXE:exe}
    if patch_dir:
        root=Path(patch_dir)
        for path in sorted(root.rglob('*')):
            if path.is_symlink():raise CoreError('UPDATE_INVALID')
            if path.is_file():
                name='patch/'+path.relative_to(root).as_posix();relative(name);paths[name]=path
    manifest={'schema':2 if len(paths)>1 else 1,'app':APP_ID,'version':VERSION,'build':BUILD,'core_release':CORE_RELEASE,
              'files':{name:{'size':path.stat().st_size,'sha256':sha256(path)} for name,path in paths.items()}}
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('update.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        for name,path in paths.items():archive.write(path,name)
    inspect_zip(destination);return Path(destination)

# All values are read as data from job.json. No paths are interpolated as code.
POWERSHELL=r'''
$ErrorActionPreference = 'Stop'
$job = Get-Content -LiteralPath __JOB__ -Raw -Encoding UTF8 | ConvertFrom-Json
$target = [string]$job.target
$pending = $target + '.nee-updating'
$backup = $target + '.nee-previous'
$failed = $target + '.nee-failed'
$replaced = $false
$run = $null
$script:patchApplied = @()
$journal = Join-Path ([IO.Path]::GetDirectoryName(__JOB__)) 'patch-journal.json'
function Assert-Path($path) {
    $root = [IO.Path]::GetDirectoryName([string]$job.target)
    $full = [IO.Path]::GetFullPath($path)
    if (-not $full.StartsWith($root + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'UPDATE_INVALID' }
    $cursor=$full
    while ($cursor -and $cursor.Length -ge $root.Length) {
        if (Test-Path -LiteralPath $cursor) {
            $item=Get-Item -Force -LiteralPath $cursor
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'UPDATE_INVALID' }
        }
        if ($cursor -eq $root) { break }
        $cursor=[IO.Path]::GetDirectoryName($cursor)
    }
}
function Restore-Patches {
    for ($n=$script:patchApplied.Count-1; $n -ge 0; $n--) {
        $entry=$script:patchApplied[$n];Assert-Path ([string]$entry.target)
        if ($entry.old_sha256) {
            if (-not (Hash-Is $entry.backup $entry.old_sha256)) { throw 'UPDATE_ROLLBACK_FAILED' }
            [IO.File]::Copy([string]$entry.backup,[string]$entry.target,$true)
        } else { Remove-Item -LiteralPath $entry.target -Force -ErrorAction SilentlyContinue }
    }
}
# A restarted onefile exe must unpack as a new independent application.
$env:PYINSTALLER_RESET_ENVIRONMENT = '1'
function Hash-Is($path, $hash) {
    return ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -eq $hash)
}
function Result($status, $code) {
    $value = @{status=$status;code=$code;version=$job.version;build=$job.build;update_id=$job.update_id} | ConvertTo-Json
    [IO.File]::WriteAllText([string]$job.result, $value, [Text.UTF8Encoding]::new($false))
}
function Start-Client {
    $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
    return Start-Process -FilePath $target -WorkingDirectory ([IO.Path]::GetDirectoryName($target)) -PassThru
}
try {
    Result 'running' 'UPDATE_WAITING_EXIT'
    $process = Get-Process -Id $job.pid -ErrorAction SilentlyContinue
    if ($process -and -not $process.WaitForExit(120000)) { throw 'UPDATE_EXIT_TIMEOUT' }
    # Re-running this exact job after a helper/PC interruption is recovery only.
    if (Test-Path -LiteralPath $journal) {
        $script:patchApplied=@(Get-Content -LiteralPath $journal -Raw -Encoding UTF8 | ConvertFrom-Json)
        Restore-Patches
        if (Test-Path -LiteralPath $backup) {
            if (-not (Hash-Is $backup $job.old_sha256)) { throw 'UPDATE_ROLLBACK_FAILED' }
            if (-not (Hash-Is $target $job.old_sha256)) { [IO.File]::Replace($backup,$target,$failed,$true) }
        }
        Remove-Item -LiteralPath $journal -Force -ErrorAction SilentlyContinue
        Result 'failed' 'UPDATE_RECOVERED'
        Start-Client | Out-Null
        exit 0
    }
    if (-not (Hash-Is $job.staged $job.sha256)) { throw 'UPDATE_HASH_MISMATCH' }
    if (-not (Hash-Is $target $job.old_sha256)) { throw 'UPDATE_TARGET_CHANGED' }
    # Save an empty journal BEFORE replacing the executable as well.
    [IO.File]::WriteAllText($journal, '[]', [Text.UTF8Encoding]::new($false))
    [IO.File]::Copy([string]$job.staged,$pending,$true)
    if (-not (Hash-Is $pending $job.sha256)) { throw 'UPDATE_HASH_MISMATCH' }
    # The onefile bootloader may still hold the exe after its Python child exits.
    $installed = $false
    for ($i=0; $i -lt 90; $i++) {
        try {
            [IO.File]::Replace($pending,$target,$backup,$true)
            $installed=$true; $replaced=$true; break
        } catch { Start-Sleep -Milliseconds 500 }
    }
    if (-not $installed) { throw 'UPDATE_REPLACE_FAILED' }
    if (-not (Hash-Is $target $job.sha256)) { throw 'UPDATE_HASH_MISMATCH' }
    foreach ($entry in $job.patches) {
        Assert-Path ([string]$entry.target)
        if (-not (Hash-Is $entry.staged $entry.sha256)) { throw 'UPDATE_HASH_MISMATCH' }
        $exists = Test-Path -LiteralPath $entry.target
        if ($entry.old_sha256) {
            if (-not $exists -or -not (Hash-Is $entry.target $entry.old_sha256)) { throw 'UPDATE_TARGET_CHANGED' }
            [IO.File]::Copy([string]$entry.target,[string]$entry.backup,$false)
        } elseif ($exists) { throw 'UPDATE_TARGET_CHANGED' }
        $script:patchApplied += $entry
        [IO.File]::WriteAllText($journal, (@($script:patchApplied) | ConvertTo-Json -Depth 8 -Compress), [Text.UTF8Encoding]::new($false))
        $parent = [IO.Path]::GetDirectoryName([string]$entry.target)
        [IO.Directory]::CreateDirectory($parent) | Out-Null
        Assert-Path ([string]$entry.target)
        [IO.File]::Copy([string]$entry.staged,[string]$entry.target,$true)
        if (-not (Hash-Is $entry.target $entry.sha256)) { throw 'UPDATE_HASH_MISMATCH' }
    }
    $check = Start-Process -FilePath $target -ArgumentList '--self-check' -PassThru
    $null = $check.Handle
    if (-not $check.WaitForExit(60000)) {
        & "$env:SystemRoot\System32\taskkill.exe" /PID $check.Id /T /F | Out-Null
        $check.WaitForExit(10000) | Out-Null
        throw 'UPDATE_SELF_CHECK_FAILED'
    }
    if ($check.ExitCode -ne 0) { throw 'UPDATE_SELF_CHECK_FAILED' }
    Result 'installed' 'UPDATE_RESTARTING'
    if ($job.startup_ack) { $env:NEE_CLIENT_STARTUP_ACK = [string]$job.startup_ack }
    $run = Start-Client
    $null = $run.Handle
    if ($job.startup_ack) {
        $started = $false
        for ($i=0; $i -lt 240; $i++) {
            if (Test-Path -LiteralPath $job.startup_ack) {
                $ack = Get-Content -LiteralPath $job.startup_ack -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($ack.version -eq $job.version -and $ack.build -eq $job.build) { $started=$true; break }
            }
            if ($run.HasExited) { break }
            Start-Sleep -Milliseconds 250
        }
        if (-not $started) { throw 'UPDATE_RESTART_FAILED' }
    }
    Remove-Item -LiteralPath $journal -Force -ErrorAction SilentlyContinue
    Result 'succeeded' 'UPDATE_INSTALLED'
} catch {
    $code = [string]$_.Exception.Message
    if ($code -notmatch '^UPDATE_[A-Z_]+$') { $code='UPDATE_FAILED' }
    try {
        Remove-Item Env:NEE_CLIENT_STARTUP_ACK -ErrorAction SilentlyContinue
        if ($run -and -not $run.HasExited) {
            & "$env:SystemRoot\System32\taskkill.exe" /PID $run.Id /T /F | Out-Null
            $run.WaitForExit(10000) | Out-Null
        }
        Restore-Patches
        if ($replaced) {
            if (-not (Hash-Is $backup $job.old_sha256)) { throw 'UPDATE_ROLLBACK_FAILED' }
            $restored=$false
            for ($i=0; $i -lt 90; $i++) {
                try { [IO.File]::Replace($backup,$target,$failed,$true); $restored=$true; break }
                catch { Start-Sleep -Milliseconds 500 }
            }
            if (-not $restored) { throw 'UPDATE_ROLLBACK_FAILED' }
        }
        Remove-Item -LiteralPath $journal -Force -ErrorAction SilentlyContinue
        Result 'failed' $code
        # Never open a second Client while the old parent is still saving its data.
        if (-not (Get-Process -Id $job.pid -ErrorAction SilentlyContinue)) {
            Start-Client | Out-Null
        }
    } catch { Result 'failed' 'UPDATE_ROLLBACK_FAILED' }
}
'''

def prepare_update(zip_path,target=None,expected=None):
    if sys.platform!="win32" or not getattr(sys,"frozen",False): raise CoreError("UPDATE_EXE_ONLY")
    target=Path(target or sys.executable).resolve()
    if target.name!=EXE: raise CoreError("UPDATE_EXE_NAME")
    manifest,name=inspect_zip(zip_path)
    if expected is not None and manifest!=expected: raise CoreError("UPDATE_INVALID")
    # Fail before shutdown if the exe directory cannot accept a replacement.
    with tempfile.NamedTemporaryFile(dir=target.parent,prefix="nee-update-probe-"): pass
    BASE.mkdir(parents=True,exist_ok=True)
    directory=Path(tempfile.mkdtemp(prefix="nee-client-update-"))
    try:
        staged=directory/EXE
        with zipfile.ZipFile(zip_path) as archive,archive.open(name) as stream,staged.open("wb") as out:
            shutil.copyfileobj(stream,out,1024*1024)
        from .patching import target as patch_target
        patch_entries=[];prefix=name[:-len(EXE)]
        with zipfile.ZipFile(zip_path) as archive:
            for index,(patch_name,item) in enumerate(manifest['files'].items()):
                if patch_name==EXE:continue
                destination=patch_target(target.parent,patch_name)
                if destination.exists() and not destination.is_file():raise CoreError('UPDATE_INVALID')
                stage=directory/('patch-'+str(index))
                with archive.open(prefix+patch_name) as source,stage.open('wb') as out:shutil.copyfileobj(source,out,1024*1024)
                if sha256(stage)!=item['sha256']:raise CoreError('UPDATE_HASH_MISMATCH')
                patch_entries.append({'name':patch_name,'target':str(destination),'staged':str(stage),'sha256':item['sha256'],
                    'old_sha256':sha256(destination) if destination.exists() else None,'backup':str(directory/('patch-backup-'+str(index)))})
        # Resource overlays apply only to this exact Client version/build.
        receipt={'version':manifest['version'],'build':manifest['build'],'files':{x['name']:x['sha256'] for x in patch_entries}}
        receipt_stage=directory/'installed-patches.json';receipt_stage.write_text(json.dumps(receipt),encoding='utf-8')
        receipt_target=target.parent/'installed-patches.json'
        if receipt_target.is_symlink() or (receipt_target.exists() and not receipt_target.is_file()):raise CoreError('UPDATE_INVALID')
        patch_entries.append({'name':'installed-patches.json','target':str(receipt_target),'staged':str(receipt_stage),'sha256':sha256(receipt_stage),
            'old_sha256':sha256(receipt_target) if receipt_target.exists() else None,'backup':str(directory/'receipt-backup.json')})
        wanted=manifest["files"][EXE]["sha256"]
        if sha256(staged)!=wanted: raise CoreError("UPDATE_HASH_MISMATCH")
        job={"update_id":secrets.token_hex(16),"pid":os.getpid(),"target":str(target),"staged":str(staged),"sha256":wanted,
            "old_sha256":sha256(target),"patches":patch_entries,"result":str(BASE/"update-result.json"),
            "version":manifest["version"],"build":manifest["build"],"startup_ack":str(directory/"started.json")}
        job_path=directory/"job.json"
        job_path.write_text(json.dumps(job,ensure_ascii=False),encoding="utf-8")
        script=directory/"update.ps1"
        script.write_text(POWERSHELL.replace("__JOB__","'"+str(job_path).replace("'","''")+"'"),encoding="utf-8-sig")
        return script
    except Exception:
        shutil.rmtree(directory,ignore_errors=True)
        raise

def restart_environment():
    environment=dict(os.environ)
    environment["PYINSTALLER_RESET_ENVIRONMENT"]="1"
    environment.pop("NEE_CLIENT_STARTUP_ACK",None)
    if sys.platform.startswith("linux"):
        if "LD_LIBRARY_PATH_ORIG" in environment: environment["LD_LIBRARY_PATH"]=environment["LD_LIBRARY_PATH_ORIG"]
        else: environment.pop("LD_LIBRARY_PATH",None)
    return environment

def wait_helper_ready(process,job_path,timeout=10):
    """Do not shut down the old Client until its helper confirms this job."""
    job=json.loads(Path(job_path).read_text("utf-8"))
    result=Path(job["result"])
    deadline=time.monotonic()+timeout
    while True:
        try: value=json.loads(result.read_text("utf-8-sig"))
        except (OSError,ValueError): value={}
        if value.get("update_id")==job["update_id"]:
            if value.get("status") in ("running","installed","succeeded"):return
            if value.get("status")=="failed":raise CoreError("UPDATE_HELPER_START_FAILED")
        if process.poll() is not None:raise CoreError("UPDATE_HELPER_START_FAILED")
        if time.monotonic()>=deadline:raise CoreError("UPDATE_HELPER_START_TIMEOUT")
        time.sleep(.05)

def launch_update(script):
    script=Path(script).resolve()
    shell=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    environment=restart_environment()
    # A windowed onefile executable has no usable console streams. Give
    # PowerShell explicit handles; DETACHED_PROCESS overrides CREATE_NO_WINDOW.
    import ctypes
    kernel=ctypes.windll.kernel32
    previous=ctypes.create_unicode_buffer(32768)
    kernel.GetDllDirectoryW(len(previous),previous)
    kernel.SetDllDirectoryW(None)
    process=None
    try:
        with (script.parent/"helper-output.log").open("ab",buffering=0) as log:
            process=subprocess.Popen([str(shell),"-NoLogo","-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",str(script)],
                creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                close_fds=True,env=environment,cwd=str(script.parent))
        (script.parent/"helper-process.json").write_text(json.dumps({"pid":process.pid}),encoding="utf-8")
        wait_helper_ready(process,script.parent/"job.json")
        from nee_core.protocol import atomic_write
        atomic_write(BASE/'update-pending.json',json.dumps({'script':str(script),'sha256':sha256(script)}).encode())
        return process
    except Exception:
        # A delayed helper must not replace this exe after a failed launch.
        if process is not None and process.poll() is None:
            process.terminate()
            try: process.wait(timeout=5)
            except subprocess.TimeoutExpired: process.kill();process.wait(timeout=5)
        raise
    finally:
        kernel.SetDllDirectoryW(previous.value or None)

def recover_update():
    """Resume the staged helper's rollback after an interrupted package update."""
    if sys.platform!='win32' or not getattr(sys,'frozen',False):return False
    pointer=BASE/'update-pending.json'
    try:
        if pointer.is_symlink() or pointer.stat().st_size>16384:return False
        value=json.loads(pointer.read_text('utf-8'));script=Path(value['script'])
        directory=script.parent
        if script.name!='update.ps1' or not directory.name.startswith('nee-client-update-') or directory.parent.resolve()!=Path(tempfile.gettempdir()).resolve() or script.is_symlink():return False
        if sha256(script)!=value['sha256']:return False
        result=json.loads((BASE/'update-result.json').read_text('utf-8-sig'))
        if result.get('status') in ('succeeded','failed'):
            pointer.unlink(missing_ok=True);return False
        if not (directory/'patch-journal.json').exists():return False
        import ctypes
        helper=json.loads((directory/'helper-process.json').read_text('utf-8'))
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype=ctypes.c_void_p
        handle=kernel.OpenProcess(0x1000,False,int(helper['pid']))
        if handle:
            kernel.CloseHandle.argtypes=[ctypes.c_void_p];kernel.CloseHandle(handle);return False
        job=json.loads((directory/'job.json').read_text('utf-8'))
        if Path(job['target']).resolve()!=Path(sys.executable).resolve():return False
        launch_update(script);return True
    except (OSError,ValueError,KeyError,TypeError):return False

def restart_client(root):
    command=[sys.executable]+([] if getattr(sys,"frozen",False) else [str(Path(root)/"app.py")])+sys.argv[1:]
    environment=restart_environment()
    if sys.platform=="win32":
        import ctypes
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        previous=ctypes.create_unicode_buffer(32768);kernel.GetDllDirectoryW(len(previous),previous);kernel.SetDllDirectoryW(None)
        try:return subprocess.Popen(command,cwd=str(Path(sys.executable).resolve().parent) if getattr(sys,"frozen",False) else str(root),env=environment,close_fds=True)
        finally:kernel.SetDllDirectoryW(previous.value or None)
    return subprocess.Popen(command,cwd=str(root),env=environment,close_fds=True)

def acknowledge_startup():
    path=os.environ.pop("NEE_CLIENT_STARTUP_ACK",None)
    if path:
        from nee_core.protocol import atomic_write
        atomic_write(path,json.dumps({"version":VERSION,"build":BUILD,"pid":os.getpid()}).encode())

if __name__=="__main__":
    make_zip(sys.argv[1],sys.argv[2],sys.argv[3] if len(sys.argv)>3 else None)
