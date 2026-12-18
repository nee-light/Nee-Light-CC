"""Windows current-user DPAPI encryption; no plaintext fallback."""
import ctypes
import os
from nee_core.protocol import CoreError


def _crypt(raw,decrypt=False):
    if os.name!="nt": raise CoreError("WINDOWS_CREDENTIAL_STORE_REQUIRED")
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[("size",wintypes.DWORD),("data",ctypes.POINTER(ctypes.c_ubyte))]
    buffer=ctypes.create_string_buffer(raw)
    source=Blob(len(raw),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    target=Blob()
    library=ctypes.WinDLL("crypt32",use_last_error=True)
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p]
    kernel.LocalFree.restype=ctypes.c_void_p
    function=library.CryptUnprotectData if decrypt else library.CryptProtectData
    function.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,
        ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    function.restype=wintypes.BOOL
    # UI_FORBIDDEN, without LOCAL_MACHINE: use the current Windows user's protection.
    if not function(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target)):
        raise CoreError("CREDENTIAL_DECRYPT_FAILED" if decrypt else "CREDENTIAL_SAVE_FAILED")
    try: return ctypes.string_at(target.data,target.size)
    finally: kernel.LocalFree(ctypes.cast(target.data,ctypes.c_void_p))

def protect(raw): return _crypt(raw)
def unprotect(raw): return _crypt(raw,True)

