"""Public history only. Immutable day files + an atomic manifest/checkpoint."""
import hashlib,json,re,sys,time,uuid
from datetime import datetime,timezone
from pathlib import Path
from nee_core.protocol import CoreError,write_json,decode,require
from .external import valid_address

ROOT=None
HISTORY_DAYS=7
MAX_RECORDS=100000
MAX_DAY_BYTES=16*1024*1024
MAX_TOTAL_BYTES=64*1024*1024

def data_root():
    if ROOT is not None:return Path(ROOT)
    return (Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2])/'dat'

def directory(chain,profile):
    require(chain in ('polygon','solana') and valid_address(chain,profile.get('address','')),'PUBLIC_ADDRESS_INVALID')
    address=profile['address'].lower() if chain=='polygon' else profile['address']
    digest=hashlib.sha256((chain+'-mainnet\0'+address+'\0'+profile['rpc']).encode()).hexdigest()
    return data_root()/('pol' if chain=='polygon' else 'sol')/'hist'/digest

def encode(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')

def clean_row(chain,profile,row,now):
    require(type(row) is dict,'HISTORY_STORE_INVALID');asset=row.get('asset');direction=row.get('direction');at=row.get('time');tx=row.get('txid');ident=row.get('id');amount=row.get('amount')
    require(asset in (('NTT','POL') if chain=='polygon' else ('NEET','SOL')) and direction in ('in','out','self'),'HISTORY_STORE_INVALID')
    require(type(at) is int and 0<=at<=now+300 and type(ident) is str and len(ident)<=220,'HISTORY_STORE_INVALID')
    require(type(tx) is str and (re.fullmatch('0x[0-9a-fA-F]{64}',tx) if chain=='polygon' else re.fullmatch('[1-9A-HJ-NP-Za-km-z]{64,88}',tx)),'HISTORY_STORE_INVALID')
    require(ident.startswith(tx+':'+asset+':') and type(amount) is str and re.fullmatch(r'[0-9]{1,78}(?:\.[0-9]{1,36})?',amount),'HISTORY_STORE_INVALID')
    require(valid_address(chain,row.get('from','')) and valid_address(chain,row.get('to','')),'HISTORY_STORE_INVALID')
    own=lambda a:a.lower()==profile['address'].lower() if chain=='polygon' else a==profile['address']
    require(own(row['from']) or own(row['to']),'HISTORY_STORE_INVALID')
    expected='self' if own(row['from']) and own(row['to']) else 'out' if own(row['from']) else 'in';require(expected==direction,'HISTORY_STORE_INVALID')
    result={k:row[k] for k in ('id','asset','amount','direction','from','to','time','txid')}
    for k in ('block','log_index','slot'):
        if k in row:require(type(row[k]) is int and 0<=row[k]<2**63,'HISTORY_STORE_INVALID');result[k]=row[k]
    if 'block_hash' in row:
        require(type(row['block_hash']) is str and re.fullmatch('0x[0-9a-fA-F]{64}',row['block_hash']),'HISTORY_STORE_INVALID');result['block_hash']=row['block_hash']
    return result

class Store:
    def __init__(self,chain,profile,now=None):
        self.chain=chain;self.profile={k:profile[k] for k in ('address','rpc')};self.now=int(time.time()) if now is None else now;self.path=directory(chain,profile);self.manifest={};self.items=[];self.state={};self.reset_reason='new';self.load_ms=0;self.last_success=0
    def load(self):
        start=time.perf_counter()
        try:
            p=self.path/'state.json';require(p.stat().st_size<=2*1024*1024,'HISTORY_STORE_INVALID');m=decode(p.read_bytes())
            require(m.get('schema')==1 and m.get('chain')==self.chain and m.get('address')==self.profile['address'] and m.get('rpc')==self.profile['rpc'],'HISTORY_STORE_INVALID')
            checked=m.get('last_success_at');require(type(checked) is int and self.now-HISTORY_DAYS*86400<=checked<=self.now+300,'HISTORY_STORE_EXPIRED')
            days=m.get('days');require(type(days) is dict and len(days)<=HISTORY_DAYS+2,'HISTORY_STORE_INVALID');rows=[];total=0
            for day,ref in days.items():
                require(re.fullmatch(r'\d{4}-\d{2}-\d{2}',day) and type(ref) is dict,'HISTORY_STORE_INVALID');name=ref.get('file','')
                require(type(name) is str and re.fullmatch(day+r'-[a-f0-9]{16}\.json',name),'HISTORY_STORE_INVALID');f=self.path/name;size=f.stat().st_size;total+=size
                require(size<=MAX_DAY_BYTES and total<=MAX_TOTAL_BYTES,'HISTORY_STORE_LIMIT');raw=f.read_bytes();require(hashlib.sha256(raw).hexdigest()==ref.get('sha256'),'HISTORY_STORE_INVALID');v=decode(raw)
                require(v.get('day')==day and type(v.get('items')) is list,'HISTORY_STORE_INVALID')
                require(ref.get('bytes')==size and ref.get('count')==len(v['items']),'HISTORY_STORE_INVALID')
                for row in v['items']:
                    row=clean_row(self.chain,self.profile,row,self.now)
                    require(datetime.fromtimestamp(row['time'],timezone.utc).date().isoformat()==day,'HISTORY_STORE_INVALID')
                    if row['time']>=self.now-HISTORY_DAYS*86400:rows.append(row)
                    require(len(rows)<=MAX_RECORDS,'HISTORY_STORE_LIMIT')
            require(type(m.get('state')) is dict,'HISTORY_STORE_INVALID');scope=m['state'].get('scope',{});require(type(scope) is dict,'HISTORY_STORE_INVALID')
            for key in ('from_time','to_time','from_height','to_height','log_calls'):
                if key in scope:require(type(scope[key]) is int and scope[key]>=0,'HISTORY_STORE_INVALID')
            if 'contiguous' in scope:require(type(scope['contiguous']) is bool,'HISTORY_STORE_INVALID')
            self.state=m['state'];self.items=list({v['id']:v for v in rows}.values());self.manifest=m;self.last_success=checked;self.reset_reason=''
        except FileNotFoundError:
            self.reset_reason='new' if not (self.path/'state.json').exists() else 'invalid'
        except (OSError,ValueError,TypeError,KeyError,CoreError):self.reset_reason='invalid'
        finally:self.load_ms=(time.perf_counter()-start)*1000
        if self.reset_reason:self.state={};self.items=[];self.manifest={};self.last_success=0
        return self
    def save(self,rows,state,checked_at):
        start=time.perf_counter();cut=self.now-HISTORY_DAYS*86400;unique={}
        for row in rows:
            v=clean_row(self.chain,self.profile,row,self.now)
            if v['time']>=cut:unique[v['id']]=v
        require(len(unique)<=MAX_RECORDS,'HISTORY_STORE_LIMIT');groups={}
        for v in unique.values():groups.setdefault(datetime.fromtimestamp(v['time'],timezone.utc).date().isoformat(),[]).append(v)
        today=datetime.fromtimestamp(self.now,timezone.utc).date().isoformat();groups.setdefault(today,[])
        payloads={day:encode({'day':day,'items':sorted(items,key=lambda v:(v['time'],v['id']))}) for day,items in groups.items()}
        require(all(len(raw)<=MAX_DAY_BYTES for raw in payloads.values()) and sum(map(len,payloads.values()))<=MAX_TOTAL_BYTES,'HISTORY_STORE_LIMIT')
        self.path.mkdir(parents=True,exist_ok=True);refs={};previous=self.manifest.get('days',{})
        from nee_core.protocol import atomic_write
        for day,raw in payloads.items():
            sha=hashlib.sha256(raw).hexdigest();old=previous.get(day,{})
            if old.get('sha256')==sha and (self.path/old['file']).is_file():refs[day]=old;continue
            name=day+'-'+uuid.uuid4().hex[:16]+'.json';atomic_write(self.path/name,raw);refs[day]={'file':name,'sha256':sha,'count':len(groups[day]),'bytes':len(raw)}
        last=checked_at or self.last_success
        m={'schema':1,'chain':self.chain,**self.profile,'last_success_at':last,'days':refs,'state':state}
        write_json(self.path/'state.json',m)
        # Delete only our unreferenced public day generations after commit.
        keep={v['file'] for v in refs.values()}
        for f in self.path.glob('*.json'):
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}-[a-f0-9]{16}\.json',f.name) and f.name not in keep:
                try:f.unlink()
                except OSError:pass
        self.items=list(unique.values());self.state=state;self.manifest=m;self.last_success=last;self.reset_reason=''
        return {'bytes':sum(v['bytes'] for v in refs.values())+(self.path/'state.json').stat().st_size,'records':len(unique),'day_files':len(refs),'save_ms':round((time.perf_counter()-start)*1000),'load_ms':round(self.load_ms)}
