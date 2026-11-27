"""Package existence and first-release lookups, stdlib only, cached.

Existence: a body-less HEAD to the ecosystem registry (authoritative). First release: deps.dev's compact
version list (PyPI's /json for boto3 is 3+ MB; deps.dev is ~350 KB). A package that exists on the registry
but is not yet indexed by deps.dev is treated as brand new.
"""

import http.client
import json
import time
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
NEGATIVE_TTL_S = 86400  # 'not found' / 'not yet indexed' answers are re-checked after a day
Fetch = Callable[..., tuple[int, bytes]]  # fetch(url, method="GET") -> (status, body)


@dataclass(frozen=True)
class PackageInfo:
    first_release: datetime | None  # None: exists on the registry but not yet indexed / no release dates
    indexed: bool = True
    history_mismatch: bool = False  # registry lacks deps.dev's earliest version: possible name reuse


@dataclass(frozen=True)
class Unverified:
    reason: str


def urllib_fetch(url: str, method: str = "GET") -> tuple[int, bytes]:
    req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - fixed https registry URLs
            return resp.status, resp.read() if method != "HEAD" else b""
    except urllib.error.HTTPError as e:
        return e.code, b""


class Registry:
    def __init__(self, cache_path: Path | None = None, fetch: Fetch | None = None, clock: Callable[[], float] = time.time):
        self._fetch = fetch or urllib_fetch
        self._clock = clock
        self._path = cache_path
        self._cache: dict[str, dict] = {}
        if cache_path and cache_path.exists():
            try:
                self._cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache = {}

    def lookup(self, ecosystem: str, name: str) -> PackageInfo | None | Unverified:
        key = f"{ecosystem}:{name}"
        if key not in self._cache or self._expired(self._cache[key]):
            result = self._resolve(ecosystem, name)
            if isinstance(result, Unverified):
                return result
            self._store(key, result)
        entry = self._cache[key]
        if not entry["exists"]:
            return None
        fr = entry.get("first_release")
        return PackageInfo(datetime.fromisoformat(fr) if fr else None, entry.get("indexed", True),
                           entry.get("history_mismatch", False))

    def _resolve(self, ecosystem: str, name: str) -> dict | Unverified:
        try:
            status, _ = self._fetch(_registry_url(ecosystem, name), method="HEAD")
            if status == 404:
                return {"exists": False}
            if status != 200:
                return Unverified(f"HTTP {status}")
            dd_status, body = self._fetch(_depsdev_url(ecosystem, name), method="GET")
        except (OSError, ValueError, http.client.HTTPException) as e:  # URLError/timeouts are OSError; IncompleteRead is not
            return Unverified(str(e) or type(e).__name__)
        if dd_status == 404:
            return {"exists": True, "first_release": None, "indexed": False}
        if dd_status != 200:
            return Unverified(f"deps.dev HTTP {dd_status}")
        first = _first_release(body)
        if isinstance(first, Unverified):
            return first
        if first is None:
            return {"exists": True, "first_release": None, "indexed": True}
        version, date = first
        try:  # name reuse: deps.dev may remember versions a re-registered name no longer has
            v_status, _ = self._fetch(_version_url(ecosystem, name, version), method="HEAD")
        except (OSError, ValueError, http.client.HTTPException) as e:
            return Unverified(str(e) or type(e).__name__)
        if v_status == 404:
            return {"exists": True, "first_release": None, "indexed": True, "history_mismatch": True}
        if v_status != 200:
            return Unverified(f"HTTP {v_status}")
        return {"exists": True, "first_release": date.isoformat(), "indexed": True}

    def _expired(self, entry: dict) -> bool:
        provisional = not entry.get("exists") or entry.get("indexed") is False or entry.get("history_mismatch")
        return bool(provisional) and self._clock() - entry.get("checked_at", 0) > NEGATIVE_TTL_S

    def _store(self, key: str, value: dict) -> None:
        self._cache[key] = {**value, "checked_at": self._clock()}
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._cache, sort_keys=True), encoding="utf-8")


def _registry_url(ecosystem: str, name: str) -> str:
    if ecosystem == "pypi":
        return f"https://pypi.org/pypi/{urllib.parse.quote(name, safe='')}/json"
    return f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}"


def _depsdev_url(ecosystem: str, name: str) -> str:
    return f"https://api.deps.dev/v3/systems/{ecosystem.upper()}/packages/{urllib.parse.quote(name, safe='')}"


def _version_url(ecosystem: str, name: str, version: str) -> str:
    v = urllib.parse.quote(version, safe="")
    if ecosystem == "pypi":
        return f"https://pypi.org/pypi/{urllib.parse.quote(name, safe='')}/{v}/json"
    return f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/{v}"


def _first_release(body: bytes) -> tuple[str, datetime] | None | Unverified:
    """(version, date) of the earliest published version per deps.dev."""
    try:
        dated = [(datetime.fromisoformat(v["publishedAt"].replace("Z", "+00:00")), v["versionKey"]["version"])
                 for v in json.loads(body).get("versions", []) if v.get("publishedAt")]
        if not dated:
            return None
        date, version = min(dated)
        return version, date
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return Unverified(f"unparseable deps.dev response ({type(e).__name__})")
