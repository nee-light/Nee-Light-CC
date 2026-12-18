"""Bounded signed directories and pinned public HTTPS bootstrap endpoints.

Directory sources are distribution configuration, never ordinary user input.
Mirrors carry identical signed bytes. A mirror cannot choose another Core key.
"""
import json
import random
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
import httpx
from nee_core.protocol import CoreError, canonical, verify, require
from . import model

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[2]))
MAX_BYTES = 65536


def config():
    try:
        value = json.loads((ROOT/'assets/discovery.json').read_text('utf-8'))
        require(isinstance(value, dict), 'DISCOVERY_INVALID')
        return value
    except (OSError, ValueError):
        return {'sources': [], 'trusted_keys': {}}


def validate_directory(value, environment, settings, now=None, revision=0):
    now = int(time.time()) if now is None else now
    require(isinstance(value, dict) and set(value) == {'key_id', 'body', 'signature'}, 'DISCOVERY_INVALID')
    key = settings.get('trusted_keys', {}).get(value['key_id'])
    require(isinstance(key, str), 'DISCOVERY_UNTRUSTED')
    body = value['body']
    verify(key, 'endpoint-directory', body, value['signature'])
    require(isinstance(body, dict) and body.get('format') == 'NEE-ENDPOINT-DIRECTORY-1', 'DISCOVERY_INVALID')
    require(body.get('environment') == environment, 'WRONG_CHAIN')
    require(type(body.get('revision')) is int and body['revision'] >= revision, 'DISCOVERY_ROLLBACK')
    require(type(body.get('not_before')) is int and type(body.get('expires')) is int
            and body['not_before'] <= now < body['expires']
            and 0 < body['expires']-body['not_before'] <= 31*86400, 'DISCOVERY_EXPIRED')
    # Bind the entire mirror set to one confirmed chain and one Core key.
    model.identifier(body.get('chain_id'))
    for name in ('core_public_key', 'genesis_hash'):
        require(isinstance(body.get(name), str) and len(body[name]) == 64
                and all(c in '0123456789abcdef' for c in body[name]), 'DISCOVERY_INVALID')
    endpoints = body.get('endpoints')
    require(isinstance(endpoints, list) and 1 <= len(endpoints) <= 8, 'DISCOVERY_INVALID')
    for url in endpoints:
        require(isinstance(url, str) and urlparse(url).scheme == 'https', 'HTTPS_REQUIRED')
        model.validate_url(url, environment)
    return body


def fetch_json(http, url, maximum=MAX_BYTES, deadline=None):
    with http.stream('GET', url) as response:
        if response.status_code in (429,502,503,504):
            from .network import ClientError,retry_delay
            raise ClientError('DISCOVERY_UNAVAILABLE',response.status_code,
                              wait=retry_delay(response.headers.get('Retry-After')),retryable=True)
        require(response.status_code == 200, 'DISCOVERY_UNAVAILABLE')
        raw = bytearray()
        for chunk in response.iter_bytes():
            require(deadline is None or time.monotonic()<deadline,'DISCOVERY_UNAVAILABLE')
            require(len(raw)+len(chunk) <= maximum, 'DISCOVERY_INVALID')
            raw.extend(chunk)
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            raise CoreError('DISCOVERY_INVALID') from None


def resolve(environment, profile, cancel=None, transport=None):
    """Run only in a worker. Returns an endpoint plus authenticated pins where available."""
    settings = config()
    cached_path = model.BASE/environment/'endpoint-directory.json'
    cached = None
    high_water = 0
    try:
        require(cached_path.stat().st_size <= MAX_BYTES, 'DISCOVERY_INVALID')
        cached = json.loads(cached_path.read_text('utf-8'))
        # Check signature even for expired cache: never trust an unverified revision counter.
        key = settings.get('trusted_keys', {}).get(cached['key_id'])
        require(key, 'DISCOVERY_UNTRUSTED')
        verify(key, 'endpoint-directory', cached['body'], cached['signature'])
        require(cached['body'].get('environment')==environment, 'WRONG_CHAIN')
        high_water = cached['body']['revision']
        require(type(high_water) is int and high_water >= 0, 'DISCOVERY_INVALID')
    except (OSError, ValueError, KeyError, TypeError, CoreError):
        cached = None
        high_water = 0
    sources_value=settings.get('sources', {})
    sources = list(sources_value.get(environment, []) if isinstance(sources_value,dict) else sources_value)[:8]
    random.SystemRandom().shuffle(sources)
    directories = []
    last_code = 'DISCOVERY_NOT_DEPLOYED'
    temporary = None
    validation_error = None
    deadline=time.monotonic()+20
    with httpx.Client(timeout=httpx.Timeout(4, connect=2), follow_redirects=False,
                      trust_env=False, transport=transport) as http:
        def available():
            if cancel and cancel.is_set():raise CoreError('DISCOVERY_CANCELLED')
            return time.monotonic()<deadline
        def directory_candidates():
            nonlocal last_code,temporary
            for source in sources:
                if not available():return
                try:
                    p = urlparse(source)
                    require(p.scheme == 'https' and p.hostname and not p.username and not p.password
                            and not p.fragment, 'DISCOVERY_INVALID')
                    directory = fetch_json(http, source, deadline=deadline)
                    yield directory,validate_directory(directory, environment, settings, revision=high_water)
                except (CoreError, httpx.HTTPError, ValueError) as error:
                    last_code = getattr(error, 'code', 'DISCOVERY_UNAVAILABLE')
                    if getattr(error,'retryable',False) and (temporary is None or error.wait>temporary.wait):temporary=error
            if cached and available():
                try:yield cached,validate_directory(cached, environment, settings, revision=high_water)
                except CoreError as error:last_code=error.code
        for directory, body in directory_candidates():
            high_water=max(high_water,body['revision']);directories.append(body)
            for key in ('chain_id', 'genesis_hash', 'core_public_key'):
                require(not profile.get(key) or profile[key] == body[key], 'WRONG_CHAIN')
            urls = list(body['endpoints'])
            random.SystemRandom().shuffle(urls)
            for url in urls:
                if not available():break
                try:
                    resolved = {**profile, **{k:body[k] for k in ('chain_id', 'core_public_key', 'genesis_hash')}, 'url':url}
                    info = fetch_json(http, url+'/api/v1/client/info', deadline=deadline)
                    model.check_info(info, environment, resolved)
                    model.write_json(cached_path, directory)
                    return resolved, 'signed-directory'
                except (CoreError, httpx.HTTPError) as error:
                    last_code = getattr(error, 'code', 'DISCOVERY_UNAVAILABLE')
                    if getattr(error,'retryable',False) and (temporary is None or error.wait>temporary.wait):temporary=error
        # Packaged public bootstrap pins are release configuration. Cached local
        # ports and running processes are never discovery sources.
        bootstrap=settings.get('bootstrap',{}).get(environment)
        if not sources and not directories and bootstrap is not None:
            require(isinstance(bootstrap,dict),'DISCOVERY_INVALID')
            urls=bootstrap.get('endpoints')
            require(isinstance(urls,list) and 1<=len(urls)<=8,'DISCOVERY_INVALID')
            expected={k:bootstrap.get(k) for k in ('chain_id','core_public_key','genesis_hash')}
            model.identifier(expected['chain_id'])
            for key in ('core_public_key','genesis_hash'):
                require(isinstance(expected[key],str) and len(expected[key])==64 and all(c in '0123456789abcdef' for c in expected[key]),'DISCOVERY_INVALID')
            for key,value in expected.items():require(not profile.get(key) or profile[key]==value,'WRONG_CHAIN')
            urls=list(urls);random.SystemRandom().shuffle(urls)
            for url in urls:
                if not available():break
                model.validate_url(url,environment)
                require(urlparse(url).scheme=='https','HTTPS_REQUIRED')
                try:
                    info=fetch_json(http,url.rstrip('/')+'/api/v1/client/info',deadline=deadline)
                    resolved={**profile,**expected,'url':url}
                    model.check_info(info,environment,resolved)
                    return resolved,'pinned-https-bootstrap'
                except (httpx.HTTPError,CoreError) as error:
                    last_code=getattr(error,'code','DISCOVERY_UNAVAILABLE')
                    if last_code in ('WRONG_CHAIN','VERSION_MISMATCH','CLIENT_UPDATE_REQUIRED','WALLET_SCHEME_MISMATCH','INVALID_CORE_INFO'):
                        if validation_error is None:validation_error=error
                    if getattr(error,'retryable',False) and (temporary is None or error.wait>temporary.wait):temporary=error
    if validation_error:raise validation_error
    if temporary:raise temporary
    raise CoreError(last_code)
