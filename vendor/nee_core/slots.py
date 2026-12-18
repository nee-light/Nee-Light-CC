# Client subset, 2026-12-18. Retained routines are unchanged.
ENGINE = 'nee-slots-v1'
LINES={1:(1,),2:(1,0),3:(1,0,2)}
# Public, versioned reel strips. Their order is part of the v1 consensus rules.
REELS=(
 ('bell','watermelon','niiko','cherry','watermelon','penguin','niiko','bell','cherry','seven','watermelon','niiko','bell','cherry','watermelon','penguin','niiko','watermelon','cherry','bell'),
 ('watermelon','niiko','bell','penguin','niiko','watermelon','seven','bell','niiko','watermelon','penguin','bell','niiko','watermelon','bell','niiko','watermelon','bell','niiko','watermelon'),
 ('coin','watermelon','niiko','bell','penguin','coin','watermelon','niiko','seven','bell','coin','watermelon','niiko','bell','penguin','coin','watermelon','niiko','bell','watermelon'))

# Empty separator positions are losing stops, as on mechanical reels.
# 31 stops/reel; fixed, public v1 probabilities rather than client-side odds.
_base_reels=REELS
_reels=[]
for _col,_reel in enumerate(_base_reels):
    _strip=list(_reel)
    for _i in range(11):_strip.insert((_i*3+_col*2)%(len(_strip)+1),'blank')
    _reels.append(tuple(_strip))
REELS=tuple(_reels)
del _base_reels,_reels,_col,_reel,_strip,_i
