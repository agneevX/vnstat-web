# vnstat-web

A small, responsive dashboard for one or more [vnStat](https://humdi.net/vnstat/) installations. It can read a vnStat SQLite database directly, run `vnstat --json` locally, or consume a `json.cgi` endpoint.

## Features

- Daily, monthly, yearly, five-minute, and hourly traffic views
- Multiple servers and custom interface names
- Light and dark themes, including OLED and several terminal-inspired themes
- IEC (GiB) and SI (GB) units
- Browser-local display preferences and server configuration shared through the server
- Read-only JSON API

## Docker

The published image supports `linux/amd64` and `linux/arm64`.

```sh
docker pull ghcr.io/agneevx/vnstat-web:latest

docker run -d --name vnstat-web \
  --restart unless-stopped \
  -p 8080:8080 \
  -e PUID=1000 \
  -e PGID=1000 \
  -e TZ=America/New_York \
  -v vnstat-web-config:/config \
  -v /var/lib/vnstat/vnstat.db:/data/vnstat.db:ro \
  ghcr.io/agneevx/vnstat-web:latest
```

Open <http://localhost:8080>.

The `/config` volume stores `config.toml`. The image creates a default server
for `/data/vnstat.db` on first start. Add or change servers in the dashboard's
**Settings** dialog, or edit the TOML file directly.

### Container settings

| Variable | Default | Description |
| --- | --- | --- |
| `PUID` | `10001` | User ID used by the app process |
| `PGID` | `10001` | Group ID used by the app process |
| `TZ` | `UTC` | Container timezone |

The entrypoint changes ownership of `/config` to `PUID:PGID` at startup.

## Supported data sources

Configure each server with one of these URL values:

| Value | Source |
| --- | --- |
| `/var/lib/vnstat/vnstat.db` | vnStat SQLite database opened read-only |
| `sqlite:/var/lib/vnstat/vnstat.db` | vnStat SQLite database with an explicit prefix |
| `http://host:8685/json.cgi` | Remote `vnstat --json` endpoint |
| `https://host/json.cgi` | Remote HTTPS `vnstat --json` endpoint |
| `local:` | Run `vnstat --json` on the dashboard host |

SQLite databases can include an IANA timezone, such as `Asia/Kolkata`, so
five-minute and hourly wall-clock buckets are interpreted correctly. Set the
timezone in **Settings** for a database server.

## Configuration

When no config exists, the server creates `/config/config.toml` with a default
SQLite source. A configuration may contain multiple servers:

```toml
[[servers]]
id = "home"
name = "Home"
url = "/data/vnstat.db"
timezone = "America/New_York"

[servers.interfaces]
eth0 = "Ethernet"
wlan0 = "Wi-Fi"

[[servers]]
id = "office"
name = "Office"
url = "http://office.example:8685/json.cgi"

[servers.interfaces]
eth0 = "Primary link"
```

Save changes through **Settings** to update the TOML file. The server validates
server names, IDs, source values, interface mappings, and IANA timezones.

## Running without Docker

Requirements: Python 3.11+ (Python 3.10 may be used by installing `tomli`).

```sh
python3 server.py --config config.toml --port 8080
```

The default database source is `/var/lib/vnstat/vnstat.db`. Useful startup
options:

```text
--host       Bind address (default: 0.0.0.0)
--port       HTTP port (default: 8080)
--config     TOML config path
--url        Default database path or json.cgi URL
--local      Create a local vnstat binary source instead of a SQLite source
--vnstat     vnstat executable name (default: vnstat)
--cache      Upstream cache duration in seconds (default: 5)
--cors       Enable CORS for /api/v1
--demo       Create demo servers in a missing config
```

For example, to use a local `vnstat` installation:

```sh
python3 server.py --local --config config.toml
```

## JSON API

The public read-only API is available under `/api/v1`:

```text
GET /api/v1
GET /api/v1/servers
GET /api/v1/servers/{id}/summary
GET /api/v1/servers/{id}/daily
GET /api/v1/servers/{id}/monthly
GET /api/v1/servers/{id}/yearly
```

Series endpoints accept these query parameters:

| Parameter | Description |
| --- | --- |
| `interface` | Comma-separated interface names |
| `limit` | Number of trailing rows, or `0`/`all` for every row |
| `start` | Start date (`YYYY`, `YYYY-MM`, or `YYYY-MM-DD`) |
| `end` | End date (`YYYY`, `YYYY-MM`, or `YYYY-MM-DD`) |
| `order` | `asc` (default) or `desc` |
| `pretty` | Set to `1` or `true` for indented JSON |

All API byte values are in bytes. Daily, monthly, and yearly endpoints default
to the latest 31, 12, or all available rows respectively.

Examples:

```sh
curl http://localhost:8080/api/v1/servers
curl 'http://localhost:8080/api/v1/servers/home/daily?interface=eth0&limit=7&pretty=1'
```

Start the server with `--cors` to allow cross-origin access to `/api/v1`.
