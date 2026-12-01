"""Shared bits: config, claude binary lookup, account credentials and usage."""
import glob
import json
import os
import shutil
import time
import urllib.error
import urllib.request

HOME = os.path.expanduser("~")
CONFIG_DIR = os.path.join(HOME, ".config", "clawdito")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
STATE_FILE = os.path.join(CONFIG_DIR, "state.json")
CACHE_FILE = os.path.join(HOME, ".cache", "clawdito", "usage.json")

OAUTH_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"

DEFAULT_CONFIG = {
    "model": "haiku",
    # "auto" = the logged-in account with the most 5h headroom, or an account name
    "chat_account": "Principal",
    "usage_refresh_seconds": 300,
    "accounts": [
        {"name": "Principal", "config_dir": "~/.config/clawdito/accounts/principal",
         "desktop_profile": "~/.config/Claude"},
        {"name": "A4B", "config_dir": "~/.config/clawdito/accounts/a4b",
         "desktop_profile": "~/.config/Claude-A4B"},
        {"name": "Cuenta 3", "config_dir": "~/.config/clawdito/accounts/cuenta3"},
    ],
    # layer: "bottom" (desktop, under windows) | "background" | "top" | "overlay"
    "usage_widget": {"anchor": "top-right", "margin_x": 24, "margin_y": 48, "layer": "bottom"},
}


def load_config():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "w") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
    with open(CONFIG_FILE) as f:
        cfg = json.load(f)
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    return cfg


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    _atomic_write(STATE_FILE, state)


def _atomic_write(path, data, mode=0o644):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def find_claude():
    """The `claude` on PATH, else the newest CLI bundled with Claude Desktop."""
    p = shutil.which("claude")
    if p:
        return p
    found = glob.glob(os.path.join(HOME, ".config", "Claude", "claude-code", "*", "claude"))
    if not found:
        return None

    def ver(path):
        v = os.path.basename(os.path.dirname(path))
        return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))
    return max(found, key=ver)


def clean_env(config_dir=None):
    """Environment for a standalone CLI run: drop anything inherited from a host Claude app."""
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith("CLAUDE") or k.startswith("ANTHROPIC"))}
    if config_dir:
        env["CLAUDE_CONFIG_DIR"] = os.path.expanduser(config_dir)
    return env


# ---------------------------------------------------------------- credentials

def _cred_path(account):
    d = account.get("config_dir")
    return os.path.join(os.path.expanduser(d), ".credentials.json") if d else None


def is_logged_in(account):
    p = _cred_path(account)
    if not p or not os.path.exists(p):
        return False
    try:
        with open(p) as f:
            return bool(json.load(f).get("claudeAiOauth", {}).get("accessToken"))
    except (OSError, ValueError):
        return False


def _http_json(url, data=None, headers=None, timeout=15):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {},
                                 method="POST" if body else "GET")
    if body:
        req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "clawdito/1.0")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _access_token(account):
    """Valid access token for the account, refreshing (and saving) it if expired."""
    p = _cred_path(account)
    with open(p) as f:
        creds = json.load(f)
    oauth = creds["claudeAiOauth"]
    if oauth.get("expiresAt", 0) / 1000 > time.time() + 120:
        return oauth["accessToken"]
    tok = _http_json(TOKEN_URL, {
        "grant_type": "refresh_token",
        "refresh_token": oauth["refreshToken"],
        "client_id": OAUTH_CLIENT_ID,
    })
    oauth["accessToken"] = tok["access_token"]
    if tok.get("refresh_token"):
        oauth["refreshToken"] = tok["refresh_token"]
    oauth["expiresAt"] = int((time.time() + tok.get("expires_in", 3600)) * 1000)
    creds["claudeAiOauth"] = oauth
    _atomic_write(p, creds, 0o600)
    return oauth["accessToken"]


# ---------------------------------------------------------------- usage

def _window(d):
    if not isinstance(d, dict) or d.get("utilization") is None:
        return None
    return {"pct": float(d["utilization"]), "resets_at": d.get("resets_at")}


def _usage_live(account):
    token = _access_token(account)
    raw = _http_json(USAGE_URL, headers={
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
    })
    return {
        "source": "live",
        "five_hour": _window(raw.get("five_hour")),
        "seven_day": _window(raw.get("seven_day")),
        "seven_day_opus": _window(raw.get("seven_day_opus")),
        "seven_day_sonnet": _window(raw.get("seven_day_sonnet")),
        "fetched": time.time(),
    }


def _usage_desktop(account):
    """Last sample Claude Desktop recorded for this profile (no reset times there)."""
    prof = account.get("desktop_profile")
    if not prof:
        return None
    p = os.path.join(os.path.expanduser(prof), "plan-usage-history.json")
    try:
        with open(p) as f:
            samples = json.load(f).get("samples", [])
    except (OSError, ValueError):
        return None
    if not samples:
        return None
    s = max(samples, key=lambda s: s.get("t", 0))
    u = s.get("u", {})
    return {
        "source": "desktop",
        "five_hour": {"pct": float(u["fh"]), "resets_at": None} if "fh" in u else None,
        "seven_day": {"pct": float(u["sd"]), "resets_at": None} if "sd" in u else None,
        "fetched": s["t"] / 1000,
    }


def account_usage(account):
    err = None
    if is_logged_in(account):
        try:
            return _usage_live(account)
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}"
        except Exception as e:  # network, bad creds...
            err = type(e).__name__
    u = _usage_desktop(account)
    if u:
        u["error"] = err
        return u
    return {"source": None, "error": err or "sin sesión"}


def all_usage(cfg, max_age=None):
    """Usage for every account, cached on disk so the pet and the widget share it."""
    max_age = cfg.get("usage_refresh_seconds", 300) if max_age is None else max_age
    try:
        with open(CACHE_FILE) as f:
            cache = json.load(f)
        names = [a["name"] for a in cfg["accounts"]]
        if time.time() - cache["at"] < max_age and [x["name"] for x in cache["accounts"]] == names:
            return cache["accounts"]
    except (OSError, ValueError, KeyError):
        pass
    out = []
    for a in cfg["accounts"]:
        u = account_usage(a)
        u["name"] = a["name"]
        out.append(u)
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    _atomic_write(CACHE_FILE, {"at": time.time(), "accounts": out})
    return out


def pick_chat_account(cfg):
    """Account the pet should talk through, or None if no account is logged in."""
    logged = [a for a in cfg["accounts"] if is_logged_in(a)]
    want = cfg.get("chat_account", "auto")
    for a in logged:
        if a["name"] == want:
            return a
    if not logged:
        return None
    try:
        usage = {u["name"]: u for u in all_usage(cfg)}
    except Exception:
        return logged[0]

    def load(a):
        fh = (usage.get(a["name"]) or {}).get("five_hour") or {}
        return fh.get("pct", 50.0)
    return min(logged, key=load)
