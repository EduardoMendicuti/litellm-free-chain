import os
import json
import html
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.expanduser("~/litellm-free-chain-repo")
ENV_FILE = os.path.join(ROOT, ".env")
CONFIG_FILE = os.path.join(ROOT, "config.yaml")
LOG_FILE = os.path.join(ROOT, "logs/usage.jsonl")
PORT = 8080
HOST = "127.0.0.1"

# =====================================================================
# REAL ACCOUNT QUOTAS (edit here if your quotas change)
# =====================================================================
REAL_LIMITS = {
    "gemini-2.5-flash": {
        "rpd": 250, "tpd": 250000, "rpm": 10, "tpm": 250000,
        "source": "Google AI Studio",
        "url": "https://aistudio.google.com/usage",
    },
    "gemini-3.5-flash-lite": {
        "rpd": 500, "tpd": 1000000, "rpm": 15, "tpm": 250000,
        "source": "Google AI Studio",
        "url": "https://aistudio.google.com/usage",
    },
    "openrouter/free": {
        "rpd": 50, "tpd": None, "rpm": 20, "tpm": None,
        "source": "OpenRouter (Free Tier $0)",
        "url": "https://openrouter.ai/activity",
    },
    "openai/gpt-oss-120b": {
        "rpd": 1000, "tpd": 200000, "rpm": 30, "tpm": 8000,
        "source": "Groq Console",
        "url": "https://console.groq.com/settings/limits",
    },
    "llama-3.1-8b-instant": {
        "rpd": 14400, "tpd": 500000, "rpm": 30, "tpm": 6000,
        "source": "Groq Console",
        "url": "https://console.groq.com/settings/limits",
    },
    "qwen3.5:9b": {
        "rpd": None, "tpd": None, "rpm": None, "tpm": None,
        "source": "Ollama Local (Unlimited)",
        "url": "http://127.0.0.1:11434",
    },
}

MODEL_TO_LEVEL = {
    "gemini-2.5-flash": 1,
    "gemini-3.5-flash-lite": 2,
    "openrouter/free": 3,
    "openai/gpt-oss-120b": 4,
    "llama-3.1-8b-instant": 5,
    "qwen3.5:9b": 6,
}

# Level -> (requested model, card name, REAL_LIMITS key)
LEVELS = [
    (1, "gemini-2.5-flash", "Level 1 - Gemini 2.5 Flash", "gemini-2.5-flash"),
    (2, "gemini-3.5-flash-lite", "Level 2 - Gemini 3.5 Flash Lite", "gemini-3.5-flash-lite"),
    (3, "openrouter/free", "Level 3 - OpenRouter Free", "openrouter/free"),
    (4, "openai/gpt-oss-120b", "Level 4 - Groq gpt-oss-120b", "openai/gpt-oss-120b"),
    (5, "llama-3.1-8b-instant", "Level 5 - Groq llama-3.1-8b-instant", "llama-3.1-8b-instant"),
    (6, "qwen3.5:9b", "Level 6 - Ollama qwen3.5:9b", "qwen3.5:9b"),
]


def load_env(path=ENV_FILE):
    """Safely reads .env file (without returning its content). Returns dict of keys/values for internal use only."""
    env = {}
    if not os.path.exists(path):
        return env
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                env[k] = v
    except Exception:
        return {}
    return env


def read_config_levels(path=CONFIG_FILE):
    """Extracts the 6 'free-chain' levels from config.yaml in exact order (without external YAML libraries)."""
    levels = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return levels

    # Blocks model_name: free-chain with order
    entries = []
    for block in text.split("\n- "):
        if "model_name: free-chain" not in block:
            continue
        model_req = None
        order = None
        for line in block.splitlines():
            line = line.strip()
            if line.startswith("model:"):
                model_req = line.split(":", 1)[1].strip()
            elif line.startswith("order:"):
                try:
                    order = int(line.split(":", 1)[1].strip())
                except ValueError:
                    order = None
        if order is not None:
            entries.append((order, model_req))

    entries.sort(key=lambda x: x[0])
    for order, model_req in entries:
        levels.append({"order": order, "model_requested": model_req})
    return levels[:6]


def parse_ts(ts):
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        try:
            return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%f")
        except ValueError:
            return None


PT_TZ = ZoneInfo("America/Los_Angeles")


def today_str():
    return datetime.now(timezone.utc).astimezone(PT_TZ).strftime("%Y-%m-%d")


def _parse_rate_limit(val):
    try:
        if val is None:
            return None
        return float(val)
    except (TypeError, ValueError):
        try:
            return float(str(val))
        except Exception:
            return None


def _live_rate_limit_pct(rate_limits):
    if not rate_limits:
        return None
    remaining_req = rate_limits.get("x-ratelimit-remaining-requests")
    limit_req = rate_limits.get("x-ratelimit-limit-requests")
    remaining_tok = rate_limits.get("x-ratelimit-remaining-tokens")
    limit_tok = rate_limits.get("x-ratelimit-limit-tokens")
    pcts = []
    if remaining_req is not None and limit_req is not None:
        rem = _parse_rate_limit(remaining_req)
        lim = _parse_rate_limit(limit_req)
        if rem is not None and lim and lim > 0:
            pcts.append(max(0, round(100 - (rem / lim * 100), 1)))
    if remaining_tok is not None and limit_tok is not None:
        rem = _parse_rate_limit(remaining_tok)
        lim = _parse_rate_limit(limit_tok)
        if rem is not None and lim and lim > 0:
            pcts.append(max(0, round(100 - (rem / lim * 100), 1)))
    if not pcts:
        return None
    return min(pcts)


def compute_status():
    env = load_env()  # keys never exposed
    levels_cfg = read_config_levels()
    today = today_str()
    now = datetime.now(timezone.utc)

    # Group by model_requested (only today's records, PT date)
    today_reqs = {}
    today_tokens = {}
    last_minute_reqs = {}
    last_minute_tokens = {}
    last_error_ts = {}
    last_ok_rate_limits = {}

    minute_ago = now - timedelta(minutes=1)

    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue

                model_req = rec.get("model_requested", "unknown")
                ts_str = rec.get("timestamp", "")
                dt = parse_ts(ts_str)
                if dt is None:
                    continue
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                dt_pt = dt.astimezone(PT_TZ)

                # Filter ONLY today in PT
                if dt_pt.strftime("%Y-%m-%d") != today:
                    continue

                today_reqs[model_req] = today_reqs.get(model_req, 0) + 1
                today_tokens[model_req] = today_tokens.get(model_req, 0) + int(rec.get("total_tokens", 0) or 0)

                if dt >= minute_ago:
                    last_minute_reqs[model_req] = last_minute_reqs.get(model_req, 0) + 1
                    last_minute_tokens[model_req] = last_minute_tokens.get(model_req, 0) + int(rec.get("total_tokens", 0) or 0)

                status_val = str(rec.get("status", "ok"))
                if status_val != "ok":
                    prev = last_error_ts.get(model_req)
                    if prev is None or dt > prev:
                        last_error_ts[model_req] = dt
                else:
                    rl = rec.get("rate_limits")
                    if rl and isinstance(rl, dict):
                        prev_dt = last_ok_rate_limits.get(model_req + "_dt")
                        if prev_dt is None or dt > prev_dt:
                            last_ok_rate_limits[model_req + "_dt"] = dt
                            last_ok_rate_limits[model_req] = rl

    cooldown_limit = now - timedelta(seconds=60)

    cards = []
    active_level = None
    cooldown_levels = []

    for order, model_req, card_name, limit_key in LEVELS:
        limits = REAL_LIMITS.get(limit_key, {})
        rpd = limits.get("rpd")
        tpd = limits.get("tpd")
        rpm = limits.get("rpm")
        tpm = limits.get("tpm")

        req_today = today_reqs.get(model_req, 0)
        tok_today = today_tokens.get(model_req, 0)
        req_min = last_minute_reqs.get(model_req, 0)
        tok_min = last_minute_tokens.get(model_req, 0)

        # % remaining RPD
        pct_rpd = None
        if rpd:
            pct_rpd = max(0, round(100 - (req_today / rpd * 100), 1))

        # % remaining TPD
        pct_tpd = None
        if tpd:
            pct_tpd = max(0, round(100 - (tok_today / tpd * 100), 1))

        live_pct = _live_rate_limit_pct(last_ok_rate_limits.get(model_req))
        is_live = live_pct is not None
        if is_live:
            pct_real = live_pct
        else:
            # Real Available = min of both (100 if Ollama/local without limits)
            if pct_rpd is None and pct_tpd is None:
                pct_real = 100.0
            elif pct_rpd is None:
                pct_real = pct_tpd
            elif pct_tpd is None:
                pct_real = pct_rpd
            else:
                pct_real = min(pct_rpd, pct_tpd)

        # Cooldown: error in the last 60 seconds
        err_dt = last_error_ts.get(model_req)
        in_cooldown = err_dt is not None and err_dt >= cooldown_limit

        if not in_cooldown and active_level is None:
            active_level = order

        if in_cooldown:
            cooldown_levels.append(order)

        cards.append({
            "level": order,
            "card_name": card_name,
            "model": model_req,
            "limit_key": limit_key,
            "source": limits.get("source", ""),
            "url": limits.get("url", ""),
            "rpd": rpd,
            "tpd": tpd,
            "rpm": rpm,
            "tpm": tpm,
            "req_today": req_today,
            "tok_today": tok_today,
            "req_min": req_min,
            "tok_min": tok_min,
            "pct_rpd": pct_rpd,
            "pct_tpd": pct_tpd,
            "pct_real": pct_real,
            "is_live": is_live,
            "in_cooldown": in_cooldown,
            "tpm_warning": (tpm is not None and tok_min > 0 and (tok_min / tpm * 100) >= 80),
        })

    # If all are in cooldown, active_level stays None
    return {
        "today": today,
        "now": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "active_level": active_level,
        "cooldown_levels": cooldown_levels,
        "cards": cards,
        "env_loaded": bool(env),  # only indicates if loaded, never exposes keys
    }


CSS = """
:root{--bg:#0f172a;--card:#1e293b;--text:#f8fafc;--muted:#94a3b8;--accent:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--bad:#ef4444;}
* {box-sizing:border-box;margin:0;padding:0;}
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text);padding:20px;}
header{display:flex;align-items:center;justify-content:space-between;padding:16px 20px;border-bottom:1px solid #334155;margin-bottom:20px;background:#0b1120;}
h1{font-size:1.25rem;display:flex;align-items:center;gap:10px;}
.dot{width:8px;height:8px;border-radius:50%;background:var(--ok);animation:pulse 2s infinite;}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:0.4}}
.meta{font-size:0.85rem;color:var(--muted);}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px;}
.card{background:var(--card);border:1px solid #334155;border-radius:12px;padding:16px;display:flex;flex-direction:column;gap:10px;}
.card.level-active{border-color:var(--accent);box-shadow:0 0 14px rgba(56,189,248,0.15);}
.card.cooldown{border-color:var(--bad);}
.card h2{font-size:0.9rem;color:var(--muted);text-transform:uppercase;letter-spacing:0.05em;}
.card h3{font-size:1rem;overflow-wrap:break-word;}
.bar{height:10px;background:#334155;border-radius:6px;overflow:hidden;}
.fill{height:100%;background:var(--accent);transition:width .3s;}
.fill.warn{background:var(--warn);} .fill.bad{background:var(--bad);}
.row{font-size:0.9rem;display:flex;justify-content:space-between;gap:8px;}
.row .v{color:var(--muted);}
.row .b{font-weight:600;}
.mini{font-size:0.8rem;color:var(--muted);}
a{color:var(--accent);text-decoration:none;}
a:hover{text-decoration:underline;}
.tag{display:inline-block;font-size:0.7rem;padding:2px 8px;border-radius:4px;background:#334155;color:var(--muted);}
.tag.active{background:var(--ok);color:#000;} .tag.cooldown{background:var(--bad);color:#fff;}
.tag.live{background:var(--accent);color:#000;}
.refresh{font-size:0.75rem;color:var(--muted);margin-top:6px;}
"""

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>free-chain Dashboard</title>
<meta http-equiv="refresh" content="5">
<style>__CSS__</style></head><body>
<header>
 <h1><span class="dot"></span> free-chain Dashboard</h1>
 <div class="meta">Updated: __NOW__ &nbsp;|&nbsp; Auto-refresh: 5s &nbsp;|&nbsp; Daily cycle PT: __PT_TODAY__ | Resets at 02:00 AM CDMX</div>
</header>
<div style="margin-bottom:12px;font-size:0.9rem;color:var(--muted);">
 __STATUS_BADGE__
</div>
<div class="grid">__CARDS__</div>
</body></html>"""

CARD_TEMPLATE = """<div class="card __CLS__">
 <h2>__NAME__ __LIVE_TAG__</h2>
 <div class="bar"><div class="fill __FILLCLS__" style="width:__PCT__%"></div></div>
 <div class="row"><span>Available Today</span><strong class="b __FILLCLS__">__PCT__%</strong></div>
 <div class="row"><span>Requests Today</span><span class="b">__REQ_HOY__ / __RPD__</span></div>
 <div class="row"><span>Tokens Today</span><span class="b">__TOK_HOY__ / __TPD__</span></div>
 <div class="row mini"><span>Last minute</span><span class="b">__REQ_MIN__ rpm / __TOK_MIN__ tpm</span></div>
 <div class="row mini"><span>Source</span><a href="__URL__" target="_blank">__SOURCE__</a></div>
 <div class="refresh">Level __LEVEL__ · __COOLDOWN_TXT__</div>
</div>"""

STATUS_BADGE_TPL = '<span class="tag __CLS__">__TXT__'


def render_html(status):
    badges = []
    if status["active_level"] is not None:
        badges.append(STATUS_BADGE_TPL.replace("__CLS__", "active").replace("__TXT__", f"Active level: {status['active_level']}"))
    else:
        badges.append(STATUS_BADGE_TPL.replace("__CLS__", "cooldown").replace("__TXT__", "Active level: none (all levels in cooldown)"))
    for lv in status["cooldown_levels"]:
        badges.append(STATUS_BADGE_TPL.replace("__CLS__", "cooldown").replace("__TXT__", f"Level {lv} in Cooldown"))
    status_badge = "  ".join(badges) if badges else ""

    cards_html = []
    for c in status["cards"]:
        cls = []
        if status["active_level"] == c["level"]:
            cls.append("level-active")
        if c["in_cooldown"]:
            cls.append("cooldown")
        cls_str = " ".join(cls)

        if c["pct_real"] >= 60:
            fillcls = ""
        elif c["pct_real"] >= 30:
            fillcls = "warn"
        else:
            fillcls = "bad"

        rpd_txt = c["rpd"] if c["rpd"] is not None else "∞"
        tpd_txt = c["tpd"] if c["tpd"] is not None else "unlimited"

        card = (CARD_TEMPLATE
            .replace("__CLS__", cls_str)
            .replace("__NAME__", c["card_name"])
            .replace("__LIVE_TAG__", '<span class="tag live">Live API data</span>' if c.get("is_live") else "")
            .replace("__FILLCLS__", fillcls)
            .replace("__PCT__", f"{c['pct_real']:.1f}")
            .replace("__REQ_HOY__", str(c["req_today"]))
            .replace("__RPD__", str(rpd_txt))
            .replace("__TOK_HOY__", str(c["tok_today"]))
            .replace("__TPD__", str(tpd_txt))
            .replace("__REQ_MIN__", str(c["req_min"]))
            .replace("__TOK_MIN__", str(c["tok_min"]))
            .replace("__URL__", c["url"])
            .replace("__SOURCE__", html.escape(c["source"]))
            .replace("__LEVEL__", str(c["level"]))
            .replace("__COOLDOWN_TXT__", "COOLDOWN" if c["in_cooldown"] else "active"))
        cards_html.append(card)

    return (HTML_TEMPLATE
        .replace("__CSS__", CSS)
        .replace("__NOW__", status["now"])
        .replace("__PT_TODAY__", status["today"])
        .replace("__STATUS_BADGE__", status_badge)
        .replace("__CARDS__", "\n".join(cards_html)))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        return  # silent

    def _send(self, code, ctype, body):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/":
            status = compute_status()
            self._send(200, "text/html; charset=utf-8", render_html(status))
        elif path == "/api/status":
            status = compute_status()
            self._send(200, "application/json", json.dumps(status, ensure_ascii=False))
        else:
            self._send(404, "text/plain", "Not found")


def main():
    env = load_env()  # read locally; nothing exposed
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"Dashboard listening at {url}")
    print("Press Ctrl+C to stop.")
    try:
        webbrowser.open(url)
    except Exception as e:
        print(f"Could not automatically open browser: {e}")
    server.serve_forever()


if __name__ == "__main__":
    main()
