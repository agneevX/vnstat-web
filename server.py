#!/usr/bin/env python3
"""vnStat dashboard server. Stdlib only (Python 3.11+ for TOML, or `pip install tomli`).

  python3 server.py                     # config.toml next to this file, port 8080
  python3 server.py --config my.toml --port 9000
  python3 server.py --demo              # first run only: creates a config with fake demo servers

Read-only JSON API (all sizes are bytes; dates are the vnStat host's calendar dates):
  GET /api/v1/servers                                   configured servers
  GET /api/v1/servers/<id>/summary                      today / this month / this year / all-time per interface
  GET /api/v1/servers/<id>/daily|monthly|yearly         upload/download totals per day / month / year
      ?interface=eth0[,wlan0]  &limit=N (0 = all)  &start=YYYY[-MM[-DD]]  &end=...  &order=asc|desc  &pretty=1

A server in the config can be:
  /var/lib/vnstat/vnstat.db             path to a vnStat SQLite database, opened read-only (also sqlite:/path)
  http(s)://host:8685/json.cgi          vergoh/vnstat docker image
  local:                                run `vnstat --json` on this machine
  demo:<anything>                       generated sample data
"""
import argparse, base64, calendar, json, math, os, random, re, sqlite3, subprocess, threading, time, urllib.error, urllib.request, zlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    try:
        import tomli as tomllib
    except ModuleNotFoundError:
        tomllib = None

ROOT = Path(__file__).parent

# ───────────────────────────── app icons (embedded so the dashboard stays two files) ─────────────────────────────
ICON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512"><title>vnStat</title><defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#16213a"/><stop offset="1" stop-color="#070a12"/></linearGradient><linearGradient id="dn" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7db6ff"/><stop offset="1" stop-color="#3f86f2"/></linearGradient><linearGradient id="up" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#e6a8ff"/><stop offset="1" stop-color="#c77bf5"/></linearGradient><clipPath id="c0"><rect x="90.0" y="254" width="62" height="150" rx="20"/></clipPath><clipPath id="c1"><rect x="180.0" y="168" width="62" height="236" rx="20"/></clipPath><clipPath id="c2"><rect x="270.0" y="214" width="62" height="190" rx="20"/></clipPath><clipPath id="c3"><rect x="360.0" y="104" width="62" height="300" rx="20"/></clipPath></defs><rect width="512" height="512" rx="112" fill="url(#bg)"/><g transform="translate(256 256) scale(1.0) translate(-256 -256)"><g clip-path="url(#c0)"><rect x="90.0" y="254" width="62" height="150" fill="url(#up)"/><rect x="90.0" y="302.0" width="62" height="102.0" fill="url(#dn)"/><rect x="90.0" y="299.0" width="62" height="3" fill="#070a12" opacity=".55"/></g><g clip-path="url(#c1)"><rect x="180.0" y="168" width="62" height="236" fill="url(#up)"/><rect x="180.0" y="243.5" width="62" height="160.5" fill="url(#dn)"/><rect x="180.0" y="240.5" width="62" height="3" fill="#070a12" opacity=".55"/></g><g clip-path="url(#c2)"><rect x="270.0" y="214" width="62" height="190" fill="url(#up)"/><rect x="270.0" y="274.8" width="62" height="129.2" fill="url(#dn)"/><rect x="270.0" y="271.8" width="62" height="3" fill="#070a12" opacity=".55"/></g><g clip-path="url(#c3)"><rect x="360.0" y="104" width="62" height="300" fill="url(#up)"/><rect x="360.0" y="200.0" width="62" height="204.0" fill="url(#dn)"/><rect x="360.0" y="197.0" width="62" height="3" fill="#070a12" opacity=".55"/></g></g></svg>'
def _b(*parts): return base64.b64decode("".join(parts))
ICON_PNG = {
    'apple-touch-icon.png': _b(
    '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'
    ),
    'icon-192.png': _b(
    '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'
    'VAMAljPtA3q9UsQAAAAASUVORK5CYII='
    ),
    'icon-512.png': _b(
    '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'
    'cCq+b9h3kbbhkXYAII8is1xNbL5qPqwOL3vht1390h++vnT0CtjtA04PX/qRD/zRTz3kbW97xdH6f1h/o/01V3/0d37uERf+5YsY'
    'k+bj0G11a25PHN/sX97xomd/xvs/8PfS/pCxCy/skJ+i/b++7x0ves59bvqut5ipDmL92zvse4IOnxB/ppYbvvG3n/dzD7/6Kv1J'
    'X77lyL4c6rNve/srXvczj7jsox/s9m14zvzHrk8WLfo93Inx1zt79pqX/dDLXvztp+OvHT43DqXnqq4/qKcdAIW/aPRS/RnIE3vC'
    'vEbIJn3v61/3s3/9c59/2bvfiogRV2NUMNV6Dp0cvvC6687/01974XPu/eEPvWsler70Bd/63t/8pss+8B7rPCVx6ingS6782NmX'
    '/+jv/NeHna3xL7UhvLKXr19Qh8Vb1rr3ytded/Xzf+Gzr33pD19y1ZWcxWHstNcnwd/sQ//6nv/xjX/wku88Tv/p7aDSoa7z/g/8'
    'wwuf/RkXvPG3bnid3wdT9eeJoydrd8wu++e3/tXPfvbr//Tnhp6HF4fqP5/N9oMC2gHYftUfZZMnVw6lwz+/53897+ce+a5f+6rL'
    '3v/uc6j+WgqyJqIslCrMCBnwEvgLrr32xn/zh7//Q3d6xcueeva6a1YYr7/7u99//k/e98oXP/Wyj36oqhQUt6SZ+ytmmfiSq68+'
    '/09++cXPuuJ1r/2ZiNHYLq7D4i3j+tPt3/C6n33Rj931/D957k2uusqs+MaPadDsZPClH/ngVS/5vuc95zPe8taXHiozZ/X/aHyt'
    '1738Jd/1x8/+jEve8hr9Mqz4nmDEz6l2s/e/+12/+pXP//lH/st73xp9HtvpuMTZ5GfpMCizw200MinaDZjBOmCdJaVrvwLqcfJS'
    'IObOXpPQ7e3veNXz/8sD3vCsTy+vfM5l7/q7S6666hyaqo1xnO2wBk2Poa3Hc/gLzp7l7vNN/vYV7/2Nr3/5D93pd3/ra4ldfC8X'
    'Bsvqu1YQrzf9+a89/8fv/pafesj1Xvsrl//r/77x1Vef6z3BvVotMiqw2+p2Uf7Ca6+52Qf/5UZ/8YJ3/sIXvORH7/yqP3iaPN1P'
    '/8X5xVserPAr/+AHfvdZd/2Hn/v8C9/0AnZC/V1yPoSL2M5TXK0IIU0W5c/UepNrrrnZe//xeq/71b/9zw9+4U98+p+/8VeJMhcN'
    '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'
    ),
    'favicon.ico': _b(
    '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'
    )
}
MANIFEST = {"name": "vnStat Dashboard", "short_name": "vnStat", "start_url": ".", "display": "standalone",
            "background_color": "#000000", "theme_color": "#000000",
            "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"},
                      {"src": "icon.svg", "sizes": "any", "type": "image/svg+xml"}]}
def _assets():
    a = {"/icon.svg": ("image/svg+xml", ICON_SVG.encode()),
         "/manifest.webmanifest": ("application/manifest+json", json.dumps(MANIFEST).encode())}
    for name, data in ICON_PNG.items():
        a["/" + name] = ("image/x-icon" if name.endswith(".ico") else "image/png", data)
    a["/apple-touch-icon-precomposed.png"] = a["/apple-touch-icon.png"]
    return a
ASSETS = _assets()
ERR_TTL = 3.0  # seconds a failed upstream result is reused (stops hammering a dead server)


# ───────────────────────────── demo data ─────────────────────────────
def demo_data(seed_str):
    now = datetime.now().replace(second=0, microsecond=0)
    rnd = random.Random(zlib.crc32(seed_str.encode()))
    k = 0.4 + rnd.random() * 1.2

    def diurnal(h):  # busiest around 9pm
        return 0.3 + 0.7 * (1 + math.cos((h - 21) / 24 * 2 * math.pi)) / 2

    def entry(dt, scale, hourly):
        f = diurnal(dt.hour) if hourly else (1.4 if dt.weekday() >= 5 else 1.0)
        rx = int(rnd.random() * scale * f * 1.2)
        e = {"id": 0, "date": {"year": dt.year, "month": dt.month, "day": dt.day},
             "rx": rx, "tx": int(rx * (0.08 + rnd.random() * 0.12))}
        if hourly:
            e["time"] = {"hour": dt.hour, "minute": dt.minute}
        return e

    def series(base, n, step, scale, hourly, gap=None):
        # gap=(a, b): skip entries a..b steps ago, like a host that was switched off
        return [entry(base - step * i, scale, hourly) for i in range(n - 1, -1, -1) if not (gap and gap[0] <= i <= gap[1])]

    def months(n, scale):
        out, y, m = [], now.year, now.month
        for _ in range(n):
            rx = int(rnd.random() * scale)
            out.append({"id": 0, "date": {"year": y, "month": m}, "rx": rx, "tx": int(rx * 0.12)})
            m -= 1
            if m == 0:
                m, y = 12, y - 1
        return out[::-1]

    def years():
        out = []
        for y in (now.year - 1, now.year):
            rx = int(rnd.random() * 6e12 * k) + int(2e12 * k)
            out.append({"id": 0, "date": {"year": y}, "rx": rx, "tx": int(rx * 0.13)})
        return out

    def iface(name, f):
        t = {
            # vnStat aligns buckets: 5-min on :00/:05/..., hours on :00, days at midnight
            "fiveminute": series(now.replace(minute=now.minute - now.minute % 5), 576, timedelta(minutes=5), 60e6 * f * k, True, (204, 420)),
            "hour": series(now.replace(minute=0), 24 * 14, timedelta(hours=1), 700e6 * f * k, True, (20, 62)),
            "day": series(now.replace(hour=0, minute=0), 400, timedelta(days=1), 14e9 * f * k, False, (9, 12)),
            "month": months(24, 420e9 * f * k),
            "year": years(),
        }
        t["total"] = {"rx": sum(e["rx"] for e in t["year"]), "tx": sum(e["tx"] for e in t["year"])}
        first = now - timedelta(days=399)
        return {"name": name, "alias": "", "traffic": t,
                "created": {"date": {"year": first.year, "month": first.month, "day": first.day}}}

    return {"vnstatversion": "demo", "jsonversion": "2",
            "interfaces": [iface("eth0", 1), iface("wlan0", 0.3), iface("tailscale0", 0.08)]}


# ───────────────────────────── vnStat SQLite database ─────────────────────────────
class SourceError(Exception):
    """A problem with a data source that already has a user-readable message."""


def _when(v):
    """vnStat stores a DATE as 'YYYY-MM-DD[ HH:MM:SS]' text (or an epoch). Returns a naive datetime.
    5-minute and hourly rows are the vnStat host's *local wall-clock* time (vnStat's default, UseUTC 0)."""
    if isinstance(v, (int, float)) or re.fullmatch(r"\d{9,}", str(v).strip()):
        return datetime.fromtimestamp(int(v))
    t = str(v).strip().replace("T", " ")
    if len(t) >= 19:
        return datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S")
    return datetime.strptime(t[:10], "%Y-%m-%d")


def _epoch(v, tz=None):
    """Real epoch seconds of a 5-minute/hourly DATE, reading the wall-clock in `tz` (default: this machine's zone)."""
    if isinstance(v, (int, float)) or re.fullmatch(r"\d{9,}", str(v).strip()):
        return int(v)
    dt = _when(v)
    return int(dt.replace(tzinfo=tz).timestamp() if tz else dt.timestamp())


def _zone(name):
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except Exception:
        raise SourceError(f"unknown timezone '{name}' (use a name like Asia/Kolkata or UTC)")


def _detect_tz(p, updated):
    """vnStat writes local wall-clock times, and this process may run in another zone (typically a UTC container).
    The database file's mtime is a real instant, and `interface.updated` is the same moment as the host wrote it,
    so the difference reveals the host's UTC offset. Returns a fixed-offset tzinfo, or None to keep this machine's zone."""
    try:
        now = time.time()
        mt = max(f.stat().st_mtime for f in (p, p.with_name(p.name + "-wal")) if f.exists())
        naive = _when(updated)
        as_utc = calendar.timegm(naive.timetuple())          # the wall-clock read as if it were UTC
        local = naive.timestamp()                            # ...read in this machine's zone
        off = round((as_utc - mt) / 900) * 900              # host's UTC offset; real offsets are multiples of 15 minutes
        if abs(off) > 14 * 3600 or off == round((as_utc - local) / 900) * 900:
            return None                                      # implausible, or this machine's zone already agrees
        live = now - mt < 1200                               # being written right now: mtime is trustworthy
        if live and abs(local - mt) > 1200:
            return timezone(timedelta(seconds=off))
        if not live and local - now > 1800 and as_utc - off <= now + 600 and abs(as_utc - off - mt) < 1200:
            return timezone(timedelta(seconds=off))          # stale file, but the local reading is impossible (in the future)
    except (OSError, ValueError, TypeError, OverflowError):
        pass
    return None


def read_sqlite(path, tzname=None):
    """Builds the same structure as `vnstat --json` straight from a vnStat 2.x database file."""
    tz = _zone(tzname)
    p = Path(path).expanduser()
    if not p.is_file():
        raise SourceError(f"database not found: {p}")
    base = p.resolve().as_uri()
    try:
        con = sqlite3.connect(base + "?mode=ro", uri=True, timeout=5)
        con.execute("select 1 from interface limit 1")
    except sqlite3.OperationalError:
        # read-only directories can't hold WAL's -shm file; fall back to a plain snapshot read
        con = sqlite3.connect(base + "?immutable=1", uri=True, timeout=5)
    try:
        con.execute("pragma query_only = on")   # belt and braces: this process never writes to the database
        try:
            info = dict(con.execute("select name, value from info").fetchall())
        except sqlite3.Error:
            info = {}
        try:
            rows = con.execute("select id, name, alias, created, rxtotal, txtotal from interface order by id").fetchall()
        except sqlite3.Error as e:
            raise SourceError(f"{p} doesn't look like a vnStat database ({e})")
        if tz is None:
            try:
                tz = _detect_tz(p, con.execute("select max(updated) from interface").fetchone()[0])
            except sqlite3.Error:
                pass
        out = []
        for iid, name, alias, created, rxt, txt in rows:
            traffic = {"total": {"rx": rxt or 0, "tx": txt or 0}}
            for tbl, timed in (("fiveminute", True), ("hour", True), ("day", False), ("month", False), ("year", False)):
                try:
                    data = con.execute(f"select date, rx, tx from {tbl} where interface=? order by date", (iid,)).fetchall()
                except sqlite3.Error:
                    data = []
                lst = []
                for d, rx, tx in data:
                    dt = _when(d)
                    e = {"id": len(lst), "rx": rx or 0, "tx": tx or 0}
                    e["date"] = ({"year": dt.year, "month": dt.month, "day": dt.day} if tbl in ("fiveminute", "hour", "day")
                                 else {"year": dt.year, "month": dt.month} if tbl == "month" else {"year": dt.year})
                    if timed:
                        e["time"] = {"hour": dt.hour, "minute": dt.minute}
                        try:  # exact instant, so clients can show it in their own timezone
                            e["timestamp"] = _epoch(d, tz)
                        except ValueError:
                            pass
                    lst.append(e)
                traffic[tbl] = lst
            item = {"name": name, "alias": alias or "", "traffic": traffic}
            try:
                c = _when(created)
                item["created"] = {"date": {"year": c.year, "month": c.month, "day": c.day}}
            except (ValueError, TypeError):
                pass
            out.append(item)
        return {"vnstatversion": str(info.get("vnstatversion") or "sqlite"), "jsonversion": "2", "interfaces": out}
    finally:
        con.close()


def source_kind(url):
    if re.match(r"^https?://\S+$", url):
        return "http"
    if url.startswith("local:"):
        return "local"
    if url.startswith("demo:"):
        return "demo"
    if url.startswith("sqlite:") and len(url) > 7:
        return "sqlite"
    if re.match(r"^(/|\./|\.\./|~/|[A-Za-z]:[\\/])\S", url):
        return "sqlite"
    return None


# ───────────────────────────── config ─────────────────────────────
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:32] or "server"


def _str(v, field, maxlen=200):
    if not isinstance(v, str):
        raise ValueError(f"{field} must be text")
    v = _CTRL.sub("", v).strip()
    if len(v) > maxlen:
        raise ValueError(f"{field} is too long")
    return v


def validate(cfg):
    if not isinstance(cfg, dict) or not isinstance(cfg.get("servers"), list):
        raise ValueError("expected {servers: [...]}")
    if not 1 <= len(cfg["servers"]) <= 20:
        raise ValueError("need between 1 and 20 servers")
    out, seen = [], set()
    for i, s in enumerate(cfg["servers"], 1):
        if not isinstance(s, dict):
            raise ValueError(f"server {i} is invalid")
        name = _str(s.get("name", ""), f"server {i} name", 64)
        url = _str(s.get("url", ""), f"server {i} URL", 500)
        if not name:
            raise ValueError(f"server {i} needs a name")
        if not source_kind(url):
            raise ValueError(f"server {i}: enter an http(s):// URL or the path of a vnStat database, e.g. /data/vnstat.db")
        sid = s.get("id")
        sid = sid if isinstance(sid, str) and _ID.match(sid) else _slug(name)
        base, n = sid, 2
        while sid in seen:
            sid, n = f"{base}-{n}", n + 1
        seen.add(sid)
        ifaces = {}
        raw = s.get("interfaces") or {}
        if not isinstance(raw, dict):
            raise ValueError(f"server {i} interfaces must be a map")
        for key, val in raw.items():
            key, val = _str(key, "interface name", 64), _str(val, "friendly name", 64)
            if key and val:
                ifaces[key] = val
        tzn = _str(s.get("timezone", ""), f"server {i} timezone", 64)
        if tzn:
            try:
                ZoneInfo(tzn)
            except Exception:
                raise ValueError(f"server {i}: unknown timezone '{tzn}' (e.g. Asia/Kolkata)")
        out.append({"id": sid, "name": name, "url": url, "timezone": tzn, "interfaces": ifaces})
    return {"servers": out}


def _q(s):
    return json.dumps(s, ensure_ascii=False)


def dump_toml(cfg):
    lines = ["# vnStat dashboard config. Edited from the Settings dialog (comments are not preserved).", ""]
    for s in cfg["servers"]:
        lines += ["[[servers]]", f"id = {_q(s['id'])}", f"name = {_q(s['name'])}", f"url = {_q(s['url'])}"]
        if s.get("timezone"):
            lines.append(f"timezone = {_q(s['timezone'])}")
        if s["interfaces"]:
            lines += ["", "[servers.interfaces]"] + [f"{_q(k)} = {_q(v)}" for k, v in s["interfaces"].items()]
        lines.append("")
    return "\n".join(lines)


# ───────────────────────────── app ─────────────────────────────
class App:
    def __init__(self, args):
        self.args = args
        self.path = Path(args.config)
        self.lock = threading.Lock()
        self.cache = {}
        self.cfg = self._load()

    def _default(self):
        if self.args.demo:
            servers = [{"id": "demo-home", "name": "Home (demo)", "url": "demo:home", "interfaces": {"eth0": "Ethernet"}},
                       {"id": "demo-office", "name": "Office (demo)", "url": "demo:office", "interfaces": {}}]
        else:
            servers = [{"id": "local", "name": "vnStat",
                        "url": "local:" if self.args.local else self.args.url, "interfaces": {}}]
        return {"servers": servers}

    def _load(self):
        if tomllib is None:
            raise SystemExit("Need Python 3.11+ (or `pip install tomli`) to read the TOML config.")
        if not self.path.exists():
            self._write(self._default())
            print(f"Created {self.path}")
        with open(self.path, "rb") as f:
            return validate(tomllib.load(f))

    def _write(self, cfg):
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(dump_toml(cfg), encoding="utf-8")
        os.replace(tmp, self.path)

    def save(self, new):
        cfg = validate(new)
        with self.lock:
            self._write(cfg)
            self.cfg = cfg
            self.cache.clear()
        return cfg

    def server(self, sid):
        servers = self.cfg["servers"]
        if not sid:
            return servers[0]
        return next((s for s in servers if s["id"] == sid), None)

    # -- upstream --
    def _fetch(self, srv, timeout):
        url = srv["url"]
        kind = source_kind(url)
        if kind == "demo":
            return demo_data(url)
        if kind == "sqlite":
            return read_sqlite(url[7:] if url.startswith("sqlite:") else url, srv.get("timezone"))
        if kind == "local":
            out = subprocess.run([self.args.vnstat, "--json"], capture_output=True, text=True,
                                 timeout=timeout, check=True).stdout
            data = json.loads(out)
        else:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        if not isinstance(data, dict) or "interfaces" not in data:
            raise ValueError("response is not vnStat JSON")
        # vnStat's JSON `timestamp` is the local wall-clock encoded as if it were UTC (20:15 local -> 20:15Z), not a real
        # instant. Drop it so clients use the date/time fields, which are the host's local clock as vnStat prints them.
        for itf in data.get("interfaces") or []:
            for key in ("fiveminute", "hour"):
                for e in ((itf.get("traffic") or {}).get(key)) or []:
                    if isinstance(e, dict):
                        e.pop("timestamp", None)
        return data

    def data(self, srv, boot=False):
        """Returns (bytes, status). Cached per server; concurrent callers share one upstream request."""
        with self.lock:
            ent = self.cache.setdefault(srv["id"], {"url": None, "t": 0.0, "body": None, "code": 200, "lock": threading.Lock()})
        with ent["lock"]:
            ttl = self.args.cache if ent["code"] == 200 else ERR_TTL
            if ent["body"] and ent["url"] == srv["url"] and time.time() - ent["t"] < ttl:
                return ent["body"], ent["code"]
            obj = None
            try:
                obj = self._fetch(srv, 2 if boot else 15)
                body, code = json.dumps(obj).encode(), 200
            except SourceError as e:
                body, code = json.dumps({"error": str(e)}).encode(), 502
            except FileNotFoundError:
                body, code = json.dumps({"error": f"vnstat binary not found: {self.args.vnstat}"}).encode(), 502
            except urllib.error.URLError as e:
                body, code = json.dumps({"error": f"cannot reach {srv['url']}: {getattr(e, 'reason', e)}"}).encode(), 502
            except subprocess.CalledProcessError as e:
                body, code = json.dumps({"error": f"vnstat failed: {(e.stderr or '').strip() or e.returncode}"}).encode(), 502
            except sqlite3.Error as e:
                body, code = json.dumps({"error": f"cannot read database: {e}"}).encode(), 502
            except PermissionError as e:
                body, code = json.dumps({"error": f"permission denied: {e.filename or e}"}).encode(), 502
            except Exception as e:  # noqa: BLE001 - report anything to the client
                body, code = json.dumps({"error": f"{type(e).__name__}: {e}"}).encode(), 502
            if code == 200 or not boot:  # a quick page-load probe must not poison the cache with its short timeout
                ent.update(url=srv["url"], t=time.time(), body=body, code=code, obj=obj if code == 200 else None)
            return body, code

    def view(self, srv, q, boot=False):
        """Returns (bytes, status): the on-demand slice of a server's data. Only the requested interface/periods/window is
        sent; every other interface and period is reduced to a few-byte summary."""
        body, code = self.data(srv, boot)
        if code != 200:
            return body, code
        ent = self.cache[srv["id"]]
        obj = ent.get("obj")
        if obj is None:
            obj = json.loads(body)
        return json.dumps(slice_view(obj, q), separators=(",", ":")).encode(), 200


# ───────────────────────────── on-demand slices for the dashboard ─────────────────────────────
PERIOD_KEYS = ("fiveminute", "hour", "day", "month", "year")


def _ekey(e):
    """Sortable wall-clock key of a bucket, e.g. 2026-11-28T20:15 (the date/time vnStat prints)."""
    d, t = e.get("date") or {}, e.get("time") or {}
    return f"{d.get('year', 0):04d}-{d.get('month', 1):02d}-{d.get('day', 1):02d}T{t.get('hour', 0):02d}:{t.get('minute', 0):02d}"


def _pattern(tr):
    """Average traffic per hour of day and per weekday, so the pattern charts need no raw rows in the browser."""
    out = {}
    hours = tr.get("hour") or []
    if hours:
        acc = [[0, 0, 0] for _ in range(24)]
        for e in hours:
            h = (e.get("time") or {}).get("hour")
            if isinstance(h, int) and 0 <= h < 24:
                a = acc[h]; a[0] += e.get("rx", 0); a[1] += e.get("tx", 0); a[2] += 1
        out["hour"] = [{"rx": a[0], "tx": a[1], "n": a[2]} for a in acc]
    days = tr.get("day") or []
    if days:
        acc = [[0, 0, 0] for _ in range(7)]
        for e in days:
            d = e.get("date") or {}
            try:
                wd = datetime(d["year"], d["month"], d["day"]).weekday()
            except (KeyError, ValueError, TypeError):
                continue
            a = acc[wd]; a[0] += e.get("rx", 0); a[1] += e.get("tx", 0); a[2] += 1
        out["dow"] = [{"rx": a[0], "tx": a[1], "n": a[2]} for a in acc]
    return out


def slice_view(data, q):
    """q: {interface, periods:[...], since:'YYYY-MM-DDTHH:MM'|None, pattern:bool}. Without interface/periods → legacy full data."""
    if not q:
        return data
    iface, periods, since = q.get("interface"), [p for p in (q.get("periods") or []) if p in PERIOD_KEYS], q.get("since")
    out = {k: v for k, v in data.items() if k != "interfaces"}
    ifs = []
    for itf in data.get("interfaces") or []:
        tr = itf.get("traffic") or {}
        o = {k: v for k, v in itf.items() if k != "traffic"}
        o["traffic"] = {"total": tr.get("total")}
        meta = {}
        for k in PERIOD_KEYS:
            lst = tr.get(k) or []
            if lst:
                first = min(lst, key=_ekey)
                meta[k] = {"count": len(lst), "first": {x: first[x] for x in ("date", "time", "timestamp") if x in first}}
        o["meta"] = meta
        if itf.get("name") == iface:
            for k in periods:
                o["traffic"][k] = [e for e in (tr.get(k) or []) if not since or _ekey(e) >= since]
            if q.get("pattern"):
                o["pattern"] = _pattern(tr)
        ifs.append(o)
    out["interfaces"] = ifs
    return out


_SINCE_RE = re.compile(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$")


def parse_view_query(qs):
    """Builds the slice request from a query string; None means the legacy full-data response."""
    if not any(k in qs for k in ("interface", "periods", "overview")):
        return None
    since = (qs.get("since") or [""])[0]
    if since and not _SINCE_RE.match(since):
        since = ""
    if since and len(since) == 10:
        since += "T00:00"
    return {"interface": (qs.get("interface") or [""])[0],
            "periods": [x for x in ((qs.get("periods") or [""])[0]).split(",") if x],
            "since": since or None, "pattern": (qs.get("pattern") or ["0"])[0] in ("1", "true")}


# ───────────────────────────── public read-only JSON API: /api/v1 ─────────────────────────────
class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


API_PERIODS = {"daily": "day", "monthly": "month", "yearly": "year"}
_KEY_RE = {"daily": r"\d{4}-\d{2}-\d{2}", "monthly": r"\d{4}-\d{2}", "yearly": r"\d{4}"}
_DEFAULT_LIMIT = {"daily": 31, "monthly": 12, "yearly": 0}


def _key(period, d):
    if period == "daily":
        return f"{d['year']:04d}-{d['month']:02d}-{d['day']:02d}"
    if period == "monthly":
        return f"{d['year']:04d}-{d['month']:02d}"
    return f"{d['year']:04d}"


def _row(key, rx, tx):
    return {"date": key, "rx": rx, "tx": tx, "total": rx + tx}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _vnstat_json(app, srv):
    body, code = app.data(srv)
    data = json.loads(body)
    if code != 200:
        raise ApiError(502, data.get("error", "upstream error"))
    return data


def _iface_view(srv, itf):
    names = srv.get("interfaces") or {}
    return {"name": itf["name"], "label": names.get(itf["name"]) or itf.get("alias") or itf["name"]}


def _server_stub(srv):
    return {"id": srv["id"], "name": srv["name"]}


def api_servers(app):
    return {"servers": [{**_server_stub(s), "links": {
        "summary": f"/api/v1/servers/{s['id']}/summary",
        "daily": f"/api/v1/servers/{s['id']}/daily",
        "monthly": f"/api/v1/servers/{s['id']}/monthly",
        "yearly": f"/api/v1/servers/{s['id']}/yearly"}} for s in app.cfg["servers"]]}


def api_summary(app, srv):
    data = _vnstat_json(app, srv)
    now = datetime.now()
    want = {"today": ("daily", now.strftime("%Y-%m-%d")), "this_month": ("monthly", now.strftime("%Y-%m")),
            "this_year": ("yearly", now.strftime("%Y"))}
    out = []
    for itf in data["interfaces"]:
        tr = itf.get("traffic", {})
        item = _iface_view(srv, itf)
        for label, (period, key) in want.items():
            hit = next((e for e in tr.get(API_PERIODS[period], []) if _key(period, e["date"]) == key), None)
            item[label] = {**_row(key, hit["rx"], hit["tx"]), "recorded": True} if hit else {**_row(key, 0, 0), "recorded": False}
        t = tr.get("total") or {"rx": 0, "tx": 0}
        item["all_time"] = {"rx": t["rx"], "tx": t["tx"], "total": t["rx"] + t["tx"]}
        out.append(item)
    return {"server": _server_stub(srv), "generated": _now_iso(), "units": "bytes", "interfaces": out}


def _one(q, name):
    return (q.get(name) or [None])[-1]


def api_series(app, srv, period, q):
    data = _vnstat_json(app, srv)
    order = (_one(q, "order") or "asc").lower()
    if order not in ("asc", "desc"):
        raise ApiError(400, "order must be asc or desc")
    raw = _one(q, "limit")
    try:
        limit = _DEFAULT_LIMIT[period] if raw is None else (0 if raw.lower() == "all" else int(raw))
        if not 0 <= limit <= 100000:
            raise ValueError
    except ValueError:
        raise ApiError(400, "limit must be a whole number 0-100000 (0 or 'all' = everything)")
    bounds = {}
    for name in ("start", "end"):
        v = _one(q, name)
        if v is None:
            continue
        # accept a coarser prefix, e.g. start=2026 or end=2026-11 for daily data
        if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", v):
            raise ApiError(400, f"{name} must look like YYYY, YYYY-MM or YYYY-MM-DD")
        bounds[name] = v
    ifaces = data["interfaces"]
    wanted = [x.strip() for v in q.get("interface", []) for x in v.split(",") if x.strip()]
    if wanted:
        known = {i["name"] for i in ifaces}
        missing = [w for w in wanted if w not in known]
        if missing:
            raise ApiError(404, f"unknown interface: {', '.join(missing)} (available: {', '.join(sorted(known))})")
        ifaces = [i for i in ifaces if i["name"] in wanted]
    out = []
    for itf in ifaces:
        rows = sorted((_row(_key(period, e["date"]), e["rx"], e["tx"]) for e in itf.get("traffic", {}).get(API_PERIODS[period], [])),
                      key=lambda r: r["date"])
        if "start" in bounds:
            rows = [r for r in rows if r["date"] >= bounds["start"][:len(r["date"])]]
        if "end" in bounds:
            rows = [r for r in rows if r["date"] <= bounds["end"][:len(r["date"])]]
        if limit:
            rows = rows[-limit:]
        rx, tx = sum(r["rx"] for r in rows), sum(r["tx"] for r in rows)
        if order == "desc":
            rows.reverse()
        out.append({**_iface_view(srv, itf), "count": len(rows), "totals": {"rx": rx, "tx": tx, "total": rx + tx}, "data": rows})
    return {"server": _server_stub(srv), "period": period, "generated": _now_iso(), "units": "bytes", "interfaces": out}


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        def _send(self, body, code=200, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if len(body) > 1200 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                body = zlib.compress(body, 5, wbits=31)      # gzip container
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(json.dumps(obj).encode(), code)

        def _api_v1(self, u):
            q = parse_qs(u.query)
            parts = [p for p in u.path.split("/") if p][2:]          # drop "api", "v1"
            try:
                if not parts or parts == ["servers"]:
                    res = api_servers(app)
                elif parts[0] == "servers" and len(parts) in (2, 3):
                    srv = app.server(parts[1])
                    if not srv:
                        raise ApiError(404, f"unknown server: {parts[1]}")
                    what = parts[2] if len(parts) == 3 else "summary"
                    if what == "summary":
                        res = api_summary(app, srv)
                    elif what in API_PERIODS:
                        res = api_series(app, srv, what, q)
                    else:
                        raise ApiError(404, "unknown resource (use summary, daily, monthly or yearly)")
                else:
                    raise ApiError(404, "not found")
                code = 200
            except ApiError as e:
                res, code = {"error": e.msg}, e.code
            body = json.dumps(res, indent=2 if _one(q, "pretty") in ("1", "true") else None).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if app.args.cors:
                self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/api/v1" or u.path.startswith("/api/v1/"):
                return self._api_v1(u)
            if u.path in ("/", "/index.html"):
                html = (ROOT / "index.html").read_text(encoding="utf-8")
                esc = lambda s: s.replace("<", "\\u003c")  # keeps JSON from closing the script tag
                srv = app.server("")
                bq = {"periods": ["day"], "since": (datetime.now() - timedelta(days=62)).strftime("%Y-%m-%dT00:00"), "pattern": True}
                body, code = app.view(srv, bq, boot=True)
                js = "window.__CONFIG__=" + esc(json.dumps(app.cfg)) + ";"
                if code == 200:
                    boot = json.loads(body)
                    names = [i.get("name") for i in boot.get("interfaces") or []]
                    pick = "eth0" if "eth0" in names else (names[0] if names else "")
                    bq["interface"] = pick
                    body, code = app.view(srv, bq, boot=True)
                    js += "window.__BOOT__={server:" + esc(json.dumps(srv["id"])) + ",view:" + esc(json.dumps({"interface": pick, "periods": ["day"], "since": bq["since"]})) + ",data:" + esc(body.decode()) + "};"
                self._send(html.replace("<!--BOOT-->", "<script>" + js + "</script>").encode(), 200, "text/html; charset=utf-8")
            elif u.path in ASSETS:
                ctype, data = ASSETS[u.path]
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(data)
            elif u.path == "/api/config":
                self._json(app.cfg)
            elif u.path == "/api/vnstat":
                sid = (parse_qs(u.query).get("server") or [""])[0]
                srv = app.server(sid)
                if not srv:
                    return self._json({"error": "unknown server"}, 404)
                q = parse_view_query(parse_qs(u.query))
                body, code = app.view(srv, q) if q else app.data(srv)
                self._send(body, code)
            else:
                self._json({"error": "not found"}, 404)

        def do_PUT(self):
            if urlparse(self.path).path != "/api/config":
                return self._json({"error": "not found"}, 404)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 65536:
                    raise ValueError("bad body size")
                self._json(app.save(json.loads(self.rfile.read(n))))
            except (ValueError, json.JSONDecodeError) as e:
                self._json({"error": str(e)}, 400)
            except OSError as e:
                self._json({"error": f"cannot write config: {e}"}, 500)

        def log_message(self, *a):
            pass

    return H


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--config", default=str(ROOT / "config.toml"), help="TOML file holding servers and friendly names")
    p.add_argument("--url", default="/var/lib/vnstat/vnstat.db", help="first server (a vnStat database path or json.cgi URL) used when creating a new config")
    p.add_argument("--local", action="store_true", help="when creating a new config, use the local vnstat binary")
    p.add_argument("--vnstat", default="vnstat", help="vnstat binary for local: servers")
    p.add_argument("--cache", type=float, default=5, help="seconds to cache each server's response")
    p.add_argument("--cors", action="store_true", help="send Access-Control-Allow-Origin: * on /api/v1 so other web pages can read it")
    p.add_argument("--demo", action="store_true", help="when creating a new config, use demo servers")
    a = p.parse_args()
    app = App(a)
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    srv.daemon_threads = True
    print(f"Serving on http://{a.host}:{a.port}  (config: {a.config})")
    srv.serve_forever()