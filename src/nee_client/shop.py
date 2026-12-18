"""Purchase flow: local review -> sign -> committed reservation -> ONE broadcast."""
import re
import time
from cryptography.hazmat.primitives.asymmetric import ec,ed25519
from cryptography.hazmat.primitives import hashes,serialization
from nee_core.protocol import require,request_id,envelope,digest,CoreError,write_json,decode
from nee_core.shop_rules import ASSETS,MAIN,proof_message,verify_source
from . import CORE_RELEASE,model
from .external_sender import Sender,polygon_address
from .external import NTT,NEET

CHAINS={'polygon':'NTT','solana':'NEET'}


def sign_source(secret,actor,data):
    msg=proof_message(actor,data)
    raw=bytes.fromhex(secret['private'])
    if data['asset']=='NEET':
        proof=ed25519.Ed25519PrivateKey.from_private_bytes(raw).sign(msg)
    else:
        key=ec.derive_private_key(int.from_bytes(raw,'big'),ec.SECP256K1())
        proof=key.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
        proof+=key.sign(msg,ec.ECDSA(hashes.SHA256()))
    data['proof']=proof.hex()
    verify_source(actor,data)


def read(session,lookup=''):
    from urllib.parse import urlencode
    require(session.environment=='production' and session.info['chain_id']==MAIN,'WRONG_CHAIN')
    shop=session.api('GET','/api/v1/client/shop'+('?' + urlencode({'order_id':lookup}) if lookup else ''))
    require(shop['chain_id']==MAIN and shop['account']==session.wallet.account,'WRONG_CHAIN')
    for a,spec in ASSETS.items():
        cfg=shop['assets'][a]
        require(cfg['recipient']==spec['recipient'] and cfg['choices']==spec['choices']
                and type(cfg['rate']) is int and cfg['rate']>0,'SHOP_SETTINGS')
    return shop


def check(shop,a,n):
    cfg=shop['assets'][a]
    require(shop['order'] is None,'ORDER_PENDING')
    require(cfg['accepting'] is True,'SHOP_'+cfg['rpc'] if cfg['rpc']!='OK' else 'SHOP_DISABLED')
    require(type(n) is int and n in ASSETS[a]['choices'],'INVALID_AMOUNT')
    units=n*cfg['rate']*10**shop['decimals']
    require(units<=int(shop['stock']),'EXCHANGE_STOCK_INSUFFICIENT')
    require(units<=int(shop['remaining']),'DAILY_LIMIT_EXCEEDED')
    return str(units)


def reserve(session,order,nonce,now,cancel):
    body=dict(actor=session.wallet.account,chain_id=MAIN,nonce=nonce,release=CORE_RELEASE,
              request_id=order['order_id'],expires_at=now+120,type='purchase.reserve',data=order)
    signed=envelope(session.wallet.key,'command',body)
    receipt=session.api('POST','/api/v1/commands',signed,retry=False)
    for _ in range(26):
        require(receipt.get('request_id')==order['order_id'] and receipt.get('actor')==body['actor']
                and receipt.get('command_hash')==digest(signed),'COMMAND_RECEIPT_INVALID')
        if receipt['status']=='COMMITTED':
            return
        require(not cancel.wait(.8),'SHOP_INTERRUPTED')
        receipt=session.api('GET','/api/v1/requests/'+order['order_id'])
    raise CoreError('SHOP_INTERRUPTED')


# Only a hint for the authenticated lookup. Never infer settlement from local history.
def pointer(account,asset):
    return model.BASE/'production'/'shop'/digest([MAIN,account])/(asset+'.json')


def marker(account,asset):
    path=pointer(account,asset)
    try:
        if path.stat().st_size<=512:
            data=decode(path.read_bytes())
            if re.fullmatch('[a-f0-9]{32}',data['id']) and type(data['height']) is int:
                return data['id'],data['height']
    except (OSError,CoreError,KeyError,TypeError,ValueError,RecursionError):
        pass
    return '',-1


def remember(account,order):
    if not order or order.get('account')!=account or order.get('asset') not in ASSETS:
        return
    asset=order['asset']
    height=order.get('height')
    oid=order.get('order_id')
    if type(height) is not int or not isinstance(oid,str) or not re.fullmatch('[a-f0-9]{32}',oid):
        return
    if height>marker(account,asset)[1]:
        try:write_json(pointer(account,asset),dict(id=oid,height=height))
        except OSError:pass  # A display preference must not block settlement.


def pending_files():
    # Wallet account or RPC may have changed after signing. Locate the original journal.
    for chain in CHAINS:
        for path in (model.BASE/'external'/chain/'transfers').glob('*/pending.json'):
            try:
                if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size>65536:
                    continue
                value=decode(path.read_bytes())
                if (type(value) is dict and value.get('chain')==chain and
                        re.fullmatch('[a-f0-9]{32}',value.get('shop_order',''))):
                    yield chain,path,value
            except (OSError,CoreError,ValueError,TypeError,RecursionError):
                continue


def order_for(data,oid):
    for key in ('selected','last','order'):
        order=data.get(key)
        if order and order.get('order_id')==oid and order.get('account')==data['account']:
            return order
    return None


def finish_purchase(sender,pending,data):
    # The account-scoped Core response and the verified signed local transfer must agree.
    order=order_for(data,pending['shop_order'])
    if not order or order.get('status') not in ('CREDITED','CANCELLED'):
        return False
    chain=sender.chain
    asset=CHAINS[chain]
    spec=ASSETS[asset]
    review=pending['review']
    source=sender.address.lower() if chain=='polygon' else sender.address
    target=review['to'].lower() if chain=='polygon' else review['to']
    rule=order.get('rule',{})
    require(pending.get('shop_account',data['account'])==data['account'] and
            order['txid']==pending['txid'] and order['asset']==review['asset']==asset and
            order['source_address']==source and order['source_amount']==review['input_amount'] and
            order['source_amount'] in [str(n) for n in spec['choices']] and
            type(review['decimals']) is int and 0<=review['decimals']<=36 and
            int(review['units'])==int(order['source_amount'])*10**review['decimals'] and
            target==rule['recipient']==spec['recipient'] and rule['token_id']==spec['token_id'],
            'EXTERNAL_CONTEXT_MISMATCH')
    require(sender.journal()==pending,'EXTERNAL_CONTEXT_MISMATCH')
    write_json(sender.path.with_name('last.json'),{'summary':dict(
        state='COMMITTED' if order['status']=='CREDITED' else 'SHOP_CLOSED',
        chain=chain,asset=asset,amount=order['source_amount'],txid=order['txid'],
        to=spec['recipient'],height=order.get('block'))})
    sender.path.unlink()
    remember(data['account'],order)
    return True


def reconcile(session,cancel):
    """Called from the existing refresh worker. No RPC, signing or broadcast."""
    if session.environment!='production' or not session.info or session.info.get('chain_id')!=MAIN:
        return
    for chain,path,value in pending_files():
        if cancel.is_set():return
        if value.get('shop_account',session.wallet.account)!=session.wallet.account:continue
        try:
            profile={field:value[field] for field in ('address','rpc')}
            sender=Sender(chain,profile)
            try:
                if sender.path!=path or sender.journal()!=value:continue
                data=read(session,value['shop_order'])
                if cancel.is_set():return
                finish_purchase(sender,value,data)
            finally:
                sender.close()
        except Exception:
            # A broken/unavailable lookup cannot invalidate a successful balance refresh.
            # Leave the journal untouched; another refresh can check it again.
            continue


def shop_status(session,sender,pending):
    account=session.wallet.account
    asset=CHAINS[sender.chain]
    other_actor=bool(pending and pending.get('shop_order') and pending.get('shop_account',account)!=account)
    oid=marker(account,asset)[0] if other_actor else (pending or {}).get('shop_order') or marker(account,asset)[0]
    require(isinstance(oid,str) and (not oid or re.fullmatch('[a-f0-9]{32}',oid)),'EXTERNAL_JOURNAL_INVALID')
    data=read(session,oid)
    if other_actor:
        data['other_actor']=True
    elif pending and pending.get('shop_order'):
        done=finish_purchase(sender,pending,data)
        if not done and not data['order']:
            data['unresolved']=True
    last=data['last']
    remember(account,last)
    previous=order_for(data,oid) if oid else None
    if not last or last.get('asset')!=asset or last.get('account')!=account:
        last=previous if previous and previous['asset']==asset else None
    data['last']=last if last and last.get('status') in ('CREDITED','CANCELLED') else None
    data.pop('selected',None)
    return data


def execute(session,op,params,cancel):
    chain=params['chain']
    asset=CHAINS[chain]
    require(session.wallet.account==params['actor'],'WRONG_CHAIN')
    profile=params['profile']
    sender=Sender(chain,profile)
    try:
        pending=sender.journal()
        if op=='shop_status':
            return shop_status(session,sender,pending)
        shop=read(session)
        remember(shop['account'],shop['last'])
        require(pending is None,'EXTERNAL_TRANSFER_PENDING')
        require(not session.journal() and not session.command_journal(),'TRANSFER_PENDING')
        cfg=shop['assets'][asset]
        n=params['n']
        units=check(shop,asset,n)
        recipient=ASSETS[asset]['recipient']
        require(ASSETS['NTT']['token_id']==NTT.lower() and ASSETS['NEET']['token_id']==NEET,'SHOP_SETTINGS')
        if op=='shop_quote':
            review=sender.quote(asset,recipient,str(n))
            require(review['decimals']==cfg['places'] and review.get('rent','0')=='0','SHOP_SETTINGS')
            return dict(n=n,asset=asset,units=units,rate=cfg['rate'],decimals=shop['decimals'],
                        revision=cfg['revision'],account=shop['account'],external=review)
        require(op=='shop_buy','INVALID_FIELDS')
        review=params['review']
        external=review['external']
        require(review['n']==n and review['asset']==asset and review['units']==units
                and review['rate']==cfg['rate'] and review['revision']==cfg['revision']
                and review['account']==shop['account'] and external['asset']==asset
                and external['input_amount']==str(n) and external['decimals']==cfg['places']
                and external['units']==str(n*10**cfg['places'])
                and external['to']==(polygon_address(recipient) if asset=='NTT' else recipient),
                'TRANSFER_REVIEW_CHANGED')
        account=session.api('GET','/api/v1/accounts/'+shop['account'])
        require(account['public_key']==session.wallet.public_key,'WRONG_CHAIN')
        nonce=account['nonce']+1
        oid=request_id(MAIN,shop['account'],nonce)
        source=sender.address.lower() if asset=='NTT' else sender.address
        order=dict(order_id=oid,asset=asset,source_address=source,source_amount=str(n),
                   amount=units,revision=cfg['revision'],start_block=cfg['height'])
        require(not cancel.is_set(),'SHOP_INTERRUPTED')
        signed=sender.prepare_signed(external,params.pop('password'),(shop['account'],order))
        require(not cancel.is_set(),'SHOP_INTERRUPTED')
        reserve(session,order,nonce,shop['now'],cancel)
        current=read(session)
        o=current['order']
        require(o and o['order_id']==oid and all(o.get(k)==v for k,v in order.items() if k!='proof')
                and o['rule']['recipient']==recipient and o['rule']['token_id']==ASSETS[asset]['token_id']
                and current['now']<o['expires_at']-30 and not cancel.is_set(),'SHOP_INTERRUPTED')
        require(0<=time.time()-external['created_at']<=120,'TRANSFER_REVIEW_CHANGED')
        require(sender.journal() is None,'EXTERNAL_TRANSFER_PENDING')
        signed['shop_order']=oid
        signed['shop_account']=shop['account']
        write_json(sender.path,signed)
        try:
            sender.broadcast(signed)
        except Exception:
            # A lost HTTP response says nothing about inclusion. Never submit again.
            current['broadcast_uncertain']=True
        remember(shop['account'],o)
        return current
    finally:
        params.pop('password',None)
        sender.close()
