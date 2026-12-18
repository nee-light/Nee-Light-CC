# Client subset, 2026-12-18. Retained routines are unchanged.
import re
from .protocol import require

def normalize_alias(value):
    require(type(value) is str and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{2,31}|2[xX][A-Za-z][A-Za-z0-9_-]{2,31}', value), 'ALIAS_INVALID')
    return value.lower()
