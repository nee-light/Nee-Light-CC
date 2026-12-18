"""Child-process-only loading of signed, inventoried optional game modules.

Publisher trust authorizes native Python code, not a Python sandbox. The
wallet process never imports these modules. Unknown app files cannot become
imports: sources are hash-checked, loaded into RAM and uniquely namespaced.
"""
import hashlib
import importlib
import importlib.abc
import importlib.util
import sys
from pathlib import Path
from nee_core.protocol import require
from .game_packages import MODULE_RUNTIME,code_digest,read_json,safe_relative

class MemoryModules(importlib.abc.MetaPathFinder,importlib.abc.Loader):
    def __init__(self,prefix,root,sources):
        self.prefix=prefix;self.root=root;self.sources={prefix:('',b'',True)}
        for name,raw in sources.items():
            parts=list(Path(name).with_suffix('').parts)
            package=parts[-1]=='__init__'
            if package:parts.pop()
            full=prefix+'.'+'.'.join(parts)
            require(full not in self.sources,'GAME_MODULE_CONFLICT')
            self.sources[full]=(name,raw,package)
    def find_spec(self,fullname,path=None,target=None):
        if fullname in self.sources:return importlib.util.spec_from_loader(fullname,self,is_package=self.sources[fullname][2])
        return None
    def create_module(self,spec):return None
    def exec_module(self,module):
        name,raw,package=self.sources[module.__name__]
        module.__file__=str(self.root/name)
        if package:module.__path__=[]
        exec(compile(raw.decode('utf-8-sig'),module.__file__,'exec',dont_inherit=True),module.__dict__)
    def close(self):
        if self in sys.meta_path:sys.meta_path.remove(self)
        for name in list(sys.modules):
            if name==self.prefix or name.startswith(self.prefix+'.'):sys.modules.pop(name,None)
        self.sources.clear()

def load(manager,aid,package_hash):
    # Callers must provide the Child host. This is not a wallet-process plugin API.
    require('--optional-game-host' in sys.argv,'GAME_HOST_REQUIRED')
    package=manager.installed(aid,pinned=package_hash)
    require(package and package['ui']['runtime']==MODULE_RUNTIME,'GAME_RUNTIME_UNSUPPORTED')
    root=package['path'];inventory=read_json(root/'installed.json')['files'];sources={}
    for name,sha in inventory.items():
        if not name.endswith('.py'):continue
        safe_relative(name,code=True);path=root/name
        require(path.resolve()==path.absolute() and not path.is_symlink(),'GAME_PACKAGE_PATH')
        raw=path.read_bytes();require(hashlib.sha256(raw).hexdigest()==sha,'GAME_PACKAGE_HASH')
        raw.decode('utf-8-sig');sources[name]=raw
    checked_sources = {n:hashlib.sha256(raw).hexdigest() for n,raw in sources.items()}
    require(code_digest({**inventory, **checked_sources})==package['module_hash'],'GAME_MODULE_HASH')
    prefix='_nee_optional_'+aid+'_'+package_hash
    require(not any(n==prefix or n.startswith(prefix+'.') for n in sys.modules),'GAME_MODULE_BUSY')
    finder=MemoryModules(prefix,root,sources);sys.meta_path.insert(0,finder)
    try:
        module_name,function=package['ui']['entrypoint'].split(':')
        module=importlib.import_module(prefix+'.'+module_name)
        require(callable(getattr(module,function,None)),'GAME_ENTRY_MISSING')
        return package,module,getattr(module,function),finder
    except BaseException:finder.close();raise
