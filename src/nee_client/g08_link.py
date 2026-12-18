"""Wire contracts for the G08 testnet broker and read-only game records."""
import re
from urllib.parse import urlencode

from nee_core.protocol import exact, require

APP_ID = "8"
API = "nee-game-host-8"
FEATURE = "neco-neko-dance-main-v1"
PATH = "/api/v1/arcade/8"
ACTIONS = ("open", "start", "finish", "abandon", "close")
SLUG = re.compile(r"[a-z0-9-]{1,64}")
IDENT = re.compile(r"[a-f0-9]{32,64}")
MAX_TRACE = 27312
TRACE_CHUNK = 16000
PROFILE_FIELDS = ("balance", "decimals", "enabled", "exp", "ending_seen", "records", "session", "songs")


def match(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def integer(value, upper=2**63 - 1):
    return type(value) is int and 0 <= value <= upper


def action(kind, value):
    require(kind in ACTIONS and type(value) is dict, "GAME_HOST_MESSAGE")
    fields = {"open": ("previous_session",), "start": ("session_id", "song"),
              "finish": ("session_id", "round_id", "trace"), "abandon": ("session_id", "round_id"),
              "close": ("session_id",)}[kind]
    exact(value, fields)
    if kind == "open":
        require(value["previous_session"] == "" or match(IDENT, value["previous_session"]), "GAME_HOST_MESSAGE")
    else:
        require(match(IDENT, value["session_id"]), "GAME_HOST_MESSAGE")
        if kind in ("finish", "abandon"):
            require(match(IDENT, value["round_id"]), "GAME_HOST_MESSAGE")
    if kind == "start":
        require(match(SLUG, value["song"]), "GAME_HOST_MESSAGE")
    if kind == "finish":
        parts = value["trace"]
        require(type(parts) is list and 1 <= len(parts) <= 2
                and all(type(s) is str and 0 < len(s) <= TRACE_CHUNK for s in parts)
                and (len(parts) == 1 or len(parts[0]) == TRACE_CHUNK), "GAME_HOST_MESSAGE")
        trace = "".join(parts)
        require(8 <= len(trace) <= MAX_TRACE and len(trace) % 4 == 0
                and match(r"[A-Za-z0-9_-]+={0,2}", trace), "GAME_HOST_MESSAGE")
    return kind, value


def checked_state(value):
    exact(value, ("action", "code", "profile"))
    require(value["action"] in ("status", *ACTIONS) and match(r"[A-Z0-9_]{1,64}", value["code"]),
            "GAME_HOST_MESSAGE")
    p = value["profile"]
    if p is None:
        return value
    exact(p, PROFILE_FIELDS)
    require(match(r"[0-9]{1,78}", p["balance"]) and integer(p["decimals"], 18)
            and type(p["enabled"]) is bool and integer(p["exp"], 3100) and type(p["ending_seen"]) is bool,
            "GAME_HOST_MESSAGE")
    songs, records = p["songs"], p["records"]
    require(type(songs) is dict and len(songs) <= 64 and all(
        match(SLUG, slug) and type(title) is str and 1 <= len(title) <= 128 for slug, title in songs.items()),
        "GAME_HOST_MESSAGE")
    require(type(records) is dict and records.keys() <= songs.keys(), "GAME_HOST_MESSAGE")
    for record in records.values():
        exact(record, ("best", "clears", "height"))
        require(all(integer(n) for n in record.values()) and record["clears"] > 0, "GAME_HOST_MESSAGE")
    session = p["session"]
    if session is not None:
        exact(session, ("id", "phase", "plays", "round", "result"))
        require(match(IDENT, session["id"]) and session["phase"] in ("active", "ended", "closed", "expired")
                and integer(session["plays"], 3), "GAME_HOST_MESSAGE")
        round_ = session["round"]
        if round_ is not None:
            exact(round_, ("id", "song", "since"))
            require(match(IDENT, round_["id"]) and match(SLUG, round_["song"])
                    and round_["song"] in songs and integer(round_["since"]), "GAME_HOST_MESSAGE")
        result = session["result"]
        if result is not None:
            exact(result, ("song", "round_id", "rank", "score", "bonus", "combo", "fast", "late", "counts",
                           "exp_before", "first_clear", "previous_best", "ending", "reward", "abandoned"))
            require(match(SLUG, result["song"]) and result["song"] in songs and match(IDENT, result["round_id"])
                    and result["rank"] in (None, "S", "A", "B", "C") and result["bonus"] in (0, 5, 10, 20)
                    and result["reward"] in (0, 21, 231) and integer(result["exp_before"], p["exp"])
                    and all(type(result[k]) is bool for k in ("first_clear", "ending", "abandoned"))
                    and all(integer(result[k]) for k in ("score", "combo", "fast", "late"))
                    and (result["previous_best"] is None or integer(result["previous_best"]))
                    and type(result["counts"]) is list and len(result["counts"]) == 5
                    and all(integer(n, 4096) for n in result["counts"]), "GAME_HOST_MESSAGE")
    return value


def read_profile(session, chain, actor, on_clock=None):
    value = session.api("GET", PATH + "/profile", retry=False)
    require((value.get("app_id"), value.get("chain_id"), value.get("account")) == (APP_ID, chain, actor),
            "WRONG_CHAIN")
    allowed = {k: value[k] for k in PROFILE_FIELDS}
    profile = checked_state({"action": "status", "code": "OK", "profile": allowed})["profile"]
    if on_clock:
        current = profile["session"] or {}
        remaining = value.get("session_remaining_seconds")
        require(remaining is None or integer(remaining, 7200), "GAME_DATA_INVALID")
        on_clock(current.get("id"), current.get("phase"), remaining)
    return profile


def read_ranking(session, chain, song):
    require(match(SLUG, song), "GAME_DATA_INVALID")
    value = session.api("GET", PATH + "/ranking?" + urlencode({"song": song}), retry=False)
    require((value.get("app_id"), value.get("chain_id"), value.get("song")) == (APP_ID, chain, song),
            "WRONG_CHAIN")
    rows = value["items"]
    require(type(rows) is list and len(rows) <= 21, "GAME_DATA_INVALID")
    for rank, row in enumerate(rows, 1):
        exact(row, ("rank", "account", "alias", "score"))
        require(row["rank"] == rank and type(row["account"]) is str and 1 <= len(row["account"]) <= 96
                and type(row["alias"]) is str and len(row["alias"]) <= 128 and integer(row["score"]),
                "GAME_DATA_INVALID")
    return rows
