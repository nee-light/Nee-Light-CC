# Client subset, 2026-12-18. Retained routines are unchanged.
from datetime import timezone, timedelta
from . import slots as legacy

ENGINE = 'nee-slots-v2'
JST = timezone(timedelta(hours=9))
REELS=tuple(tuple(x for x in reel if x!='blank') for reel in legacy.REELS)
