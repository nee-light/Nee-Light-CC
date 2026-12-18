"""Numbered Client-wide artwork and SE, independent of any game rules.

IDs stay stable. neeko_001 was retired; its former normal pose uses neeko_009.
All paths resolve from the supplied resource root, including a frozen EXE root.
"""
import hashlib
import json
import struct
import wave
from pathlib import Path

NEEKO_FILES = {
    'neeko_002': 'neeko_002_anxious.png',
    'neeko_003': 'neeko_003_happy.png',
    'neeko_004': 'neeko_004_cheer.png',
    'neeko_005': 'neeko_005_surprised.png',
    'neeko_006': 'neeko_006_expectant.png',
    'neeko_007': 'neeko_007_receive_neeco.png',
    'neeko_008': 'neeko_008_reception_large.png',
    'neeko_009': 'neeko_009_reception_small.png',
    'neeko_010': 'neeko_010_coin_eyes.png',
    'neeko_011': 'neeko_011_receive.png',
    'neeko_012': 'neeko_012_exchange_accepted.png',
    'neeko_013': 'neeko_013_exchange_received.png',
    'neeko_014': 'neeko_014_exchange_cancelled.png',
    'neeko_015': 'neeko_015_fee_reserved.png',
    'neeko_016': 'neeko_016_reward.png',
    'neeko_017': 'neeko_017_refund.png',
    'neeko_018': 'neeko_018_send.png',
    'neeko_019': 'neeko_019_fee_paid.png',
    'neeko_020': 'neeko_020_record.png',
    'neeko_021': 'neeko_021_startup_10th.png',
}
SE_FILES = {
    'SE_001': 'SE_001_lever.wav',
    'SE_002': 'SE_002_pi.wav',
    'SE_003': 'SE_003_pipi.wav',
    'SE_004': 'SE_004_pipipi.wav',
    'SE_005': 'SE_005_pilororon.wav',
    'SE_006': 'SE_006_bonus2.wav',
    'SE_007': 'SE_007_fanfare1.wav',
    'SE_008': 'SE_008_ng.wav',
    'SE_009': 'SE_009_at_hit.wav',
    'SE_010': 'SE_010_at_coin.wav',
    'SE_011': 'SE_011_bonus1.wav',
    'SE_023': 'SE_023_paper_rustle.wav',
    'SE_024': 'SE_024_opening_pin.wav',
    'SE_025': 'SE_025_message_tick_low.wav',
    'SE_026': 'SE_026_message_tick_high.wav',
    'SE_027': 'SE_027_cockpit_alarm.wav',
    'SE_028': 'SE_028_ship_warp.wav',
    'SE_029': 'SE_029_laser.wav',
    'SE_030': 'SE_030_armor_hit.wav',
    'SE_031': 'SE_031_drone_break.wav',
    'SE_032': 'SE_032_player_hit.wav',
    'SE_033': 'SE_033_boss_alert.wav',
    'SE_034': 'SE_034_boss_break.wav',
    'SE_035': 'SE_035_reward_chime.wav',
    'SE_036': 'SE_036_winner_fanfare.wav',
    'SE_037': 'SE_037_bom_launch.wav',
    'SE_038': 'SE_038_bom_blast.wav',
}
SLOT_EXPRESSIONS = {
    'normal': 'neeko_009', 'anxious': 'neeko_002', 'happy': 'neeko_003',
    'cheer': 'neeko_004', 'surprised': 'neeko_005', 'expectant': 'neeko_006',
}
SLOT_SE = dict(zip(
    ('lever', 'line_1', 'line_2', 'line_3', 'win_small', 'win_bonus',
     'win_777', 'ng', 'cherry', 'coin_change'),
    tuple(f'SE_{i:03d}' for i in range(1, 11))))
HISTORY_IMAGES = {
    '01_receive': 'neeko_011', '02_exchange_accepted': 'neeko_012',
    '03_exchange_received': 'neeko_013', '04_exchange_cancelled': 'neeko_014',
    '05_fee_reserved': 'neeko_015', '06_reward': 'neeko_016',
    '07_refund': 'neeko_017', '08_send': 'neeko_018',
    '09_fee_paid': 'neeko_019', '10_record': 'neeko_020',
    'register': 'neeko_008', 'game-default': 'neeko_010',
}
ART_ALIASES = {
    'reception-original': 'neeko_008', 'reception': 'neeko_009',
    'slot': 'neeko_010', 'startup-10th-year': 'neeko_021',
}


def neeko_path(root, asset_id):
    return Path(root) / 'assets/shared/neeko' / NEEKO_FILES[asset_id]


def se_path(root, asset_id):
    return Path(root) / 'assets/shared/se' / SE_FILES[asset_id]


def art_path(root, name):
    if name in ART_ALIASES:
        return neeko_path(root, ART_ALIASES[name])
    return Path(root) / 'assets/art' / (name + '.png')


GAME_HISTORY_IMAGES = {
    '1': 'game-1',
    '2': 'game-2',
    '3': 'game-3',
    '4': 'game-4',
    '5': 'game-5',
    '6': 'game-6',
    '7': 'game-7',
    '9': 'game-9',
    '8': 'game-8',
}


def game_history_art(app_id):
    """Display-only game identity from an explicit ledger app ID."""
    return GAME_HISTORY_IMAGES.get(str(app_id), 'game-default')


def history_art_path(root, name):
    if name in HISTORY_IMAGES:
        return neeko_path(root, HISTORY_IMAGES[name])
    return Path(root) / 'assets/art/history' / (name + '.png')


def validate_assets(root):
    """Fail self-check on missing, altered, misnumbered, or invalid shared assets."""
    base = Path(root) / 'assets/shared'
    catalog = json.loads((base / 'catalog.json').read_text(encoding='utf-8'))
    if catalog.get('schema') != 1:
        raise ValueError('SHARED_ASSET_CATALOG_SCHEMA')
    for kind, filenames in (('neeko', NEEKO_FILES), ('se', SE_FILES)):
        entries = catalog[kind]
        if set(entries) != set(filenames):
            raise ValueError('SHARED_ASSET_CATALOG_IDS:' + kind)
        if {p.name for p in (base / kind).iterdir()} != set(filenames.values()):
            raise ValueError('SHARED_ASSET_FILE_SET:' + kind)
        for ident, name in filenames.items():
            meta = entries[ident]
            path = base / kind / name
            data = path.read_bytes()
            if meta['filename'] != name or hashlib.sha256(data).hexdigest() != meta['sha256']:
                raise ValueError('SHARED_ASSET_HASH:' + ident)
            if kind == 'neeko':
                if data[:8] != b'\x89PNG\r\n\x1a\n' or struct.unpack('>II', data[16:24]) != (meta['width'], meta['height']):
                    raise ValueError('SHARED_ASSET_PNG:' + ident)
            else:
                with wave.open(str(path), 'rb') as wav:
                    if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (2, 2, 32000, 'NONE'):
                        raise ValueError('SHARED_ASSET_PCM:' + ident)
                    if wav.getnframes() != meta['frames'] or not 0 < wav.getnframes() <= 32000 * 90:
                        raise ValueError('SHARED_ASSET_DURATION:' + ident)
                    if len(wav.readframes(wav.getnframes())) != wav.getnframes() * 4:
                        raise ValueError('SHARED_ASSET_TRUNCATED:' + ident)
    return {'neeko': len(NEEKO_FILES), 'se': len(SE_FILES)}
