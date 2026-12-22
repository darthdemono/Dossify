"""Download completions from qBittorrent: its Web API, its resume files, or both.

Options: url (the Web UI address; credentials come from the environment variables named by username_env and
password_env, default QBITTORRENT_USERNAME and QBITTORRENT_PASSWORD), container (a Docker container to ask instead,
using the Web UI's local-host authentication bypass, with container_url inside it, default http://localhost:8080),
dir (the BT_backup folder), remember (default true: keep downloads whose torrent is gone)."""

import glob, http.cookiejar, json, os, subprocess, urllib.parse, urllib.request
from collections import defaultdict

from dossify import journal as J
from dossify.journal import epoch_local, nest

TIER = "optional"

_O: dict = {}   # this provider's options, set by the registry before each read


def _bdecode(data, i=0):
    if data[i:i + 1] == b"i":
        j = data.index(b"e", i)
        return int(data[i + 1:j]), j + 1
    if data[i:i + 1] == b"l":
        out, i = [], i + 1
        while data[i:i + 1] != b"e":
            v, i = _bdecode(data, i)
            out.append(v)
        return out, i + 1
    if data[i:i + 1] == b"d":
        out, i = {}, i + 1
        while data[i:i + 1] != b"e":
            k, i = _bdecode(data, i)
            v, i = _bdecode(data, i)
            out[k] = v
        return out, i + 1
    j = data.index(b":", i)
    n = int(data[i:j])
    return data[j + 1:j + 1 + n], j + 1 + n


def _api_completions():
    """(completion time, name) for every finished torrent the Web API lists; [] when it cannot be reached."""
    box = str(_O.get("container") or "")
    if box:
        inside = str(_O.get("container_url") or "http://localhost:8080").rstrip("/")
        try:
            out = subprocess.run(["docker", "exec", box, "curl", "-s", "-m", "30", inside + "/api/v2/torrents/info"],
                                 capture_output=True, text=True, timeout=60, check=True).stdout
            rows = json.loads(out)
        except Exception:
            return []
        return [(int(r["completion_on"]), r.get("name") or "") for r in rows if int(r.get("completion_on") or 0) > 0]
    base = str(_O.get("url") or "").rstrip("/")
    user = os.environ.get(str(_O.get("username_env") or "QBITTORRENT_USERNAME"), "")
    password = os.environ.get(str(_O.get("password_env") or "QBITTORRENT_PASSWORD"), "")
    if not base or not user or not password:
        return []
    try:
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        form = urllib.parse.urlencode({"username": user, "password": password}).encode()
        login = urllib.request.Request(base + "/api/v2/auth/login", data=form, headers={"Referer": base})
        if opener.open(login, timeout=20).read().decode().strip() != "Ok.":
            return []
        info = urllib.request.Request(base + "/api/v2/torrents/info", headers={"Referer": base})
        rows = json.loads(opener.open(info, timeout=30).read().decode())
    except Exception:
        return []
    return [(int(r["completion_on"]), r.get("name") or "") for r in rows if int(r.get("completion_on") or 0) > 0]


def a_torrents():
    """When a download finished, out of qBittorrent's Web API and its own resume files."""
    d = os.path.expanduser(str(_O.get("dir") or ""))   # qBittorrent BT_backup folder
    byday = defaultdict(list)
    for done, name in _api_completions():
        date, time = epoch_local(done)
        if date and name:
            byday[date].append((time, name[:90]))
    for p in sorted(glob.glob(os.path.join(d, "*.fastresume"))) if d else []:
        try:
            blob, _ = _bdecode(open(p, "rb").read())
        except Exception:
            continue
        done = blob.get(b"completed_time") or blob.get(b"completed_on") or 0
        name = blob.get(b"name") or b""
        if not name:
            tor = p[:-len(".fastresume")] + ".torrent"
            try:
                meta, _ = _bdecode(open(tor, "rb").read())
                name = (meta.get(b"info") or {}).get(b"name") or b""
            except Exception:
                pass
        if not done or not name:
            continue
        date, time = epoch_local(done)
        if date:
            byday[date].append((time, name.decode("utf-8", "replace")[:90]))
    out = []
    for date, rows in byday.items():
        rows = sorted(set(rows))
        f = nest(date, "Downloads finished:",
                 ["%s · %s" % (t, n) for t, n in rows[:12]], "torrents")
        if f:
            out.append(f)
    return J.remembered("torrents", out) if _O.get("remember", True) else out   # a removed torrent loses its resume file


READERS = {"torrents": a_torrents}
LABELS = {'torrents': 'Downloads read from the torrent client.'}
