"""Explicit, isolated profiles for local test send/receive checks."""
import os,re
from pathlib import Path
from nee_core.protocol import require

def activate(name):
    require(isinstance(name,str) and re.fullmatch(r'[a-z][a-z0-9_-]{0,31}',name) is not None,'TEST_PROFILE_INVALID')
    from . import model,updater
    model.TEST_PROFILE=name
    model.BASE=updater.BASE=Path.home()/'nee-light-data/client-v03/test-profiles'/name
    os.environ['NEE_CLIENT_TEST_PROFILE']=name

def from_arguments(args):
    name=os.environ.get('NEE_CLIENT_TEST_PROFILE','')
    if '--test-profile' in args:
        position=args.index('--test-profile')
        require(position+1<len(args),'TEST_PROFILE_INVALID');name=args[position+1]
    if name:activate(name)
