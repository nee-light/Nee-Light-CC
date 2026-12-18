"""One monotonic reel timeline; lever motion never shares this origin."""
STOPS=(2.5,2.9,3.3)
def stages(result):
    rescue=result.get('respun_reel') is not None;wild=bool(result.get('wild_rows'))
    return {'stops':STOPS,'respin_start':3.6,'respin_end':5.7 if rescue else 3.55,
            'finish':(5.7 if rescue else 3.55)+(.8 if wild else .2)}
