"""Bounded temporary public search pages; never keys or executable content."""
import hashlib,time,uuid,shutil,re
from pathlib import Path
from nee_core.protocol import write_json,decode,require
from .history_store import data_root

LIMIT=32*1024*1024
class SearchCache:
 def __init__(self,scope,spec):
  digest=hashlib.sha256(scope.encode()).hexdigest();self.root=data_root()/'nee/search'/digest;self.path=self.root/uuid.uuid4().hex;self.pages={};self.info={};self.spec=dict(spec);self.error='';self.bytes=0;self.created=int(time.time())
  self.cleanup()
 def cleanup(self):
  try:
   if not self.root.exists():return
   folders=[]
   for p in self.root.iterdir():
    if p.is_dir() and re.fullmatch('[a-f0-9]{32}',p.name) and (p/'query.json').is_file():folders.append(p)
   folders.sort(key=lambda p:p.stat().st_mtime,reverse=True)
   for i,p in enumerate(folders):
    if p!=self.path and (i>=7 or time.time()-p.stat().st_mtime>86400):shutil.rmtree(p)
  except OSError:self.error='検索用の一時ファイルを整理できませんでした。'
 def add(self,value):
  items=value['items'];rawsize=sum(len(str(v).encode()) for v in items)
  require(self.bytes+rawsize<=LIMIT,'SEARCH_CACHE_LIMIT')
  start=len(self.pages);groups=[items[i:i+10] for i in range(0,len(items),10)] or [[]]
  self.info={k:v for k,v in value.items() if k!='items'}
  for i,group in enumerate(groups):self.pages[start+i]=group
  self.bytes+=rawsize
  try:
   self.path.mkdir(parents=True,exist_ok=True)
   # Reclaim older sessions before the scope exceeds its 32 MiB target.
   other=[p for p in self.root.iterdir() if p.is_dir() and p!=self.path and re.fullmatch('[a-f0-9]{32}',p.name) and (p/'query.json').is_file()]
   size=sum(f.stat().st_size for p in [self.path]+other for f in p.glob('*.json') if f.is_file())
   for p in sorted(other,key=lambda p:p.stat().st_mtime):
    if size+rawsize<LIMIT:break
    size-=sum(f.stat().st_size for f in p.glob('*.json'));shutil.rmtree(p)
   for i,group in enumerate(groups):write_json(self.path/('page-'+str(start+i)+'.json'),group)
   write_json(self.path/'query.json',{'schema':1,'public_search':True,'created_at':self.created,'spec':self.spec,'info':self.info,'pages':len(self.pages)})
  except OSError:self.error='検索結果を一時保存できません。取得済みの結果を表示しています。'
 def page(self,index):
  require(index in self.pages,'INVALID_CURSOR')
  # In-memory verified objects are authoritative for this open search. Disk
  # files are a disposable copy and are not trusted as signed history on boot.
  return list(self.pages[index])
