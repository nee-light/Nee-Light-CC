"""Public signed-request journal, scoped to one chain and account."""
import hashlib
from . import model
def pending_path(chain,account,environment):
    return model.BASE/environment/'slots'/hashlib.sha256((chain+'\0'+account).encode()).hexdigest()/'pending.json'
