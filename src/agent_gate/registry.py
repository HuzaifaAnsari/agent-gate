"""PyPI / npm existence and first-release lookups, stdlib only, cached."""

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_gate import __version__

USER_AGENT = f"agent-gate/{__version__} (+https://github.com/HuzaifaAnsari/agent-gate)"
TIMEOUT_S = 10
Fetch = Callable[[str], tuple[int, bytes]]


@dataclass(frozen=True)
class PackageInfo:
    first_release: datetime | None  # None: name exists but has no published files


@dataclass(frozen=True)
class Unverified:
    reason: str


def urllib_fetch(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - fixed https registry URLs
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


class Registry:
    def __init__(self, cache_path: Path | None = None, fetch: Fetch | None = None):
        self._fetch = fetch or urllib_fetch
        self._path = cache_path
        self._cache: dict[str, dict] = {}
        if cache_path and cache_path.exists():
            try:
                self._cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache = {}

    def lookup(self, ecosystem: str, name: str) -> PackageInfo | None | Unverified:
        key = f"{ecosystem}:{name}"
        if key not in self._cache:
            try:
                status, body = self._fetch(_url(ecosystem, name))
            except (OSError, ValueError) as e:  # URLError/timeouts subclass OSError
                return Unverified(str(e) or type(e).__name__)
            if status == 404:
                self._store(key, {"exists": False})
            elif status == 200:
                first = _first_release(ecosystem, body)
                if isinstance(first, Unverified):
                    return first
                self._store(key, {"exists": True, "first_release": first.isoformat() if first else None})
            else:
                return Unverified(f"HTTP {status}")
        entry = self._cache[key]
        if not entry["exists"]:
            return None
        fr = entry.get("first_release")
        return PackageInfo(datetime.fromisoformat(fr) if fr else None)

    def _store(self, key: str, value: dict) -> None:
        self._cache[key] = value
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._cache, sort_keys=True), encoding="utf-8")


def _url(ecosystem: str, name: str) -> str:
    if ecosystem == "pypi":
        return f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"
    return f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}"


def _first_release(ecosystem: str, body: bytes) -> datetime | None | Unverified:
    try:
        data = json.loads(body)
        if ecosystem == "pypi":
            times = [f["upload_time_iso_8601"] for files in data.get("releases", {}).values() for f in files]
            times = times or [f["upload_time_iso_8601"] for f in data.get("urls", [])]
            return min(_parse_time(t) for t in times) if times else None
        created = data.get("time", {}).get("created")
        return _parse_time(created) if created else None
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return Unverified(f"unparseable registry response ({type(e).__name__})")


def _parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))
