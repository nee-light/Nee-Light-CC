"""Bounded main-ledger messages between the wallet and the G07 host."""
import re

from nee_core.protocol import exact, require

APP_ID = "7"
API = "nee-game-host-7"
FEATURE = "norkanoid-main-v1"
CURRENT_RULES = 2
PATH = "/api/v1/arcade/7"
ACTIONS = ("open", "finish", "close")
MAX_TRACE = 52000
TRACE_CHUNK = 16000
MAX_TRACE_CHUNKS = 4


def action(kind, value):
    require(type(value) is dict and kind in ACTIONS, "GAME_HOST_MESSAGE")
    if kind == "open":
        if "rules" in value:
            exact(value, ("lives", "rules"))
            require(type(value["rules"]) is int and value["rules"] == CURRENT_RULES, "GAME_HOST_MESSAGE")
        else:
            exact(value, ("lives",))
        require(type(value["lives"]) is int and 1 <= value["lives"] <= 5, "GAME_HOST_MESSAGE")
    else:
        exact(value, ("trace",) if kind == "finish" else ())
        if kind == "finish":
            trace = value["trace"]
            if type(trace) is list:
                require(1 <= len(trace) <= MAX_TRACE_CHUNKS
                        and all(type(chunk) is str and 1 <= len(chunk) <= TRACE_CHUNK for chunk in trace),
                        "GAME_HOST_MESSAGE")
                trace = "".join(trace)
            else:
                require(type(trace) is str and len(trace) <= 16384, "GAME_HOST_MESSAGE")
            require(4 <= len(trace) <= MAX_TRACE and re.fullmatch(r"[A-Za-z0-9_=-]+", trace),
                    "GAME_HOST_MESSAGE")
    return kind, value


def checked_state(value):
    exact(value, ("action", "code", "profile"))
    require(value["action"] in ("status", *ACTIONS) and type(value["code"]) is str
            and re.fullmatch(r"[A-Z0-9_]{1,64}", value["code"]), "GAME_HOST_MESSAGE")
    p = value["profile"]
    if p is None:
        return value
    keys = ("balance", "decimals", "enabled", "best", "run")
    exact(p, (*keys, "rules") if "rules" in p else keys)
    if "rules" in p:
        require(type(p["rules"]) is int and p["rules"] == CURRENT_RULES, "GAME_HOST_MESSAGE")
    require(type(p["balance"]) is str and re.fullmatch(r"[0-9]{1,78}", p["balance"])
            and type(p["decimals"]) is int and 0 <= p["decimals"] <= 18
            and type(p["enabled"]) is bool and type(p["best"]) is int and p["best"] >= 0,
            "GAME_HOST_MESSAGE")
    run = p["run"]
    if run is not None:
        keys = ("id", "seed", "lives", "phase", "result")
        exact(run, (*keys, "rules") if "rules" in run else keys)
        if "rules" in run:
            require(type(run["rules"]) is int and run["rules"] == CURRENT_RULES
                    and p.get("rules") == CURRENT_RULES, "GAME_HOST_MESSAGE")
        final_stage = 21 if "rules" in run else 10
        require(type(run["id"]) is str and re.fullmatch(r"[a-f0-9]{32,64}", run["id"])
                and type(run["seed"]) is str and re.fullmatch(r"[a-f0-9]{64}", run["seed"])
                and type(run["lives"]) is int and 1 <= run["lives"] <= 5
                and run["phase"] in ("playing", "finished", "closed"), "GAME_HOST_MESSAGE")
        result = run["result"]
        if run["phase"] == "finished":
            exact(result, ("score", "stage", "cleared"))
            require(type(result["score"]) is int and result["score"] >= 0
                    and type(result["stage"]) is int and 1 <= result["stage"] <= final_stage
                    and type(result["cleared"]) is bool
                    and (not result["cleared"] or result["stage"] == final_stage), "GAME_HOST_MESSAGE")
        else:
            require(result is None, "GAME_HOST_MESSAGE")
    return value


def read_profile(session, chain, actor):
    value = session.api("GET", PATH + "/profile", retry=False)
    require((value.get("app_id"), value.get("chain_id"), value.get("account")) == (APP_ID, chain, actor),
            "WRONG_CHAIN")
    p = {k: value[k] for k in ("balance", "decimals", "enabled", "best", "run")}
    if "rules" in value:
        p["rules"] = value["rules"]
    if p["run"] is not None:
        run = p["run"]
        p["run"] = {k: run[k] for k in ("id", "seed", "lives", "phase", "result")}
        if "rules" in run:
            p["run"]["rules"] = run["rules"]
    return checked_state({"action": "status", "code": "OK", "profile": p})["profile"]


def read_ranking(session, chain):
    value = session.api("GET", PATH + "/ranking", retry=False)
    require((value.get("app_id"), value.get("chain_id")) == (APP_ID, chain), "WRONG_CHAIN")
    rows = value["items"]
    require(type(rows) is list and len(rows) <= 21, "GAME_DATA_INVALID")
    for rank, row in enumerate(rows, 1):
        exact(row, ("rank", "account", "alias", "score"))
        require(row["rank"] == rank and type(row["account"]) is str and 1 <= len(row["account"]) <= 96
                and type(row["alias"]) is str and len(row["alias"]) <= 128
                and type(row["score"]) is int and row["score"] >= 0, "GAME_DATA_INVALID")
    return rows
