"""One independent, persistent verified reader, including during a game."""
import threading
from PySide6.QtCore import QThread,Signal

class MaintenanceWorker(QThread):
    value=Signal(dict);failed=Signal(str)
    def __init__(self,environment,profile,wallet,parent=None):
        super().__init__(parent);self.environment=environment;self.profile=dict(profile);self.wallet=wallet;self.stop=threading.Event()
        self.context=(environment,wallet.account if wallet else None,profile.get('url'),profile.get('chain_id'),profile.get('core_public_key'),profile.get('genesis_hash'))
    def run(self):
        from .network import Session
        from . import model
        from nee_core.protocol import require
        session=None;last_time=0;last_error=None
        try:
            while not self.stop.is_set():
                delay=5
                try:
                    if session is None:
                        session=Session(self.environment,dict(self.profile),self.wallet)
                        session.prepare(self.stop);session.info=session.api('GET','/api/v1/client/info',retry=False)
                        # Discovery may supply signed-directory or packaged HTTPS pins before
                        # a wallet exists. Never trust an unpinned info response.
                        require(all(session.profile.get(k) for k in ('chain_id','core_public_key','genesis_hash')),'DISCOVERY_UNTRUSTED')
                        model.check_info(session.info,self.environment,session.profile)
                    value=session.maintenance()
                    stamp=value.get('server_time',last_time)
                    require(stamp>=last_time-2,'MAINTENANCE_STALE')
                    last_time=max(last_time,stamp);last_error=None
                    if not self.stop.is_set():self.value.emit(value)
                except Exception as error:
                    code=getattr(error,'code','NETWORK_ERROR');delay=15
                    if code!=last_error and not self.stop.is_set():self.failed.emit(code)
                    last_error=code
                    if session:session.close();session=None
                self.stop.wait(delay)
        finally:
            if session:session.close()
