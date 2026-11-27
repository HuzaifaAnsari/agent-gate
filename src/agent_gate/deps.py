"""AG006 / AG007: newly added dependencies must exist on their registry and not be brand new."""

import json
import posixpath
import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from agent_gate.config import Config, matches
from agent_gate.diff import FileDiff
from agent_gate.findings import Finding
from agent_gate.registry import PackageInfo, Registry, Unverified
from agent_gate.rules import FileSource

_REQ_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
_JSON_DEP = re.compile(r'^\s*"(@?[A-Za-z0-9][\w.\-]*(?:/[\w.\-]+)?)"\s*:\s*"([^"]*)"')
_SEMVERISH = re.compile(r"^(\^|~|>=?|<=?|=|\*|x|latest|next|\d)")
_NON_REGISTRY = ("file:", "link:", "git", "http", "workspace:", "npm:", "portal:")
_PKG_META_KEYS = frozenset({"name", "version", "description", "main", "module", "types", "typings", "license",
                            "author", "private", "type", "homepage", "packageManager", "node", "npm", "yarn", "pnpm", "bin"})
_PKG_SECTIONS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
_REQ_GLOBS = ("**/requirements*.txt", "**/requirements/*.txt", "**/requirements*.in")


@dataclass(frozen=True)
class Dep:
    ecosystem: Literal["pypi", "npm"]
    name: str
    path: str
    line: int | None
    kind: Literal["registry", "unverifiable"]


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def added_dependencies(files: list[FileDiff], source: FileSource | None) -> list[Dep]:
    out: list[Dep] = []
    for f in files:
        if f.status == "D" or f.is_binary:
            continue
        base = posixpath.basename(f.path)
        if matches(f.path, _REQ_GLOBS):
            out += _from_requirements(f)
        elif base == "pyproject.toml":
            out += _from_pyproject(f, source)
        elif base == "package.json":
            out += _from_package_json(f, source)
    return out


def check_dependencies(files: list[FileDiff], config: Config, source: FileSource | None,
                       registry: Registry, now: datetime) -> list[Finding]:
    out = []
    for d in added_dependencies(files, source):
        if d.kind == "unverifiable":
            out.append(Finding("AG007", "warn", d.path, d.line, f"cannot verify non-registry dependency: {d.name}",
                               "Pin to a reviewed registry release, or have a maintainer approve the source."))
            continue
        info = registry.lookup(d.ecosystem, d.name)
        if info is None:
            out.append(Finding("AG006", "block", d.path, d.line, f"dependency {d.name} does not exist on {d.ecosystem}",
                               "Likely hallucinated (slopsquatting risk). Use a real, established package."))
        elif isinstance(info, Unverified):
            out.append(Finding("AG007", "warn", d.path, d.line,
                               f"UNVERIFIED: could not check {d.name} on {d.ecosystem} ({info.reason})", "Re-run with network access."))
        else:
            out += _age_finding(d, info, config, now)
    return out


def _age_finding(d: Dep, info: PackageInfo, config: Config, now: datetime) -> list[Finding]:
    if info.first_release is None:
        return [Finding("AG007", "warn", d.path, d.line, f"{d.name} exists on {d.ecosystem} but has no published files",
                        "Names with no releases are often squatted placeholders.")]
    age = (now - info.first_release).days
    if age < config.min_package_age_days:
        return [Finding("AG007", "warn", d.path, d.line,
                        f"{d.name} was first published {age} day(s) ago (< {config.min_package_age_days})",
                        "Brand-new packages are a slopsquatting vector; verify the publisher before merging.")]
    return []


def _from_requirements(f: FileDiff) -> list[Dep]:
    removed = {_req(t)[0] for _, t in f.removed} - {None}
    out = []
    for n, raw in f.added:
        name, kind = _req(raw)
        if name and (kind == "unverifiable" or name not in removed):
            out.append(Dep("pypi", name, f.path, n, kind))
    return out


def _req(raw: str) -> tuple[str | None, Literal["registry", "unverifiable"]]:
    text = raw.split(" #", 1)[0].split("\t#", 1)[0].strip()
    if not text or text.startswith("#") or text.startswith(("-r", "-c", "--")):
        return None, "registry"
    if text.startswith(("-e", "git+", "http:", "https:", "file:", ".", "/")) or "://" in text and " @ " not in text:
        return text, "unverifiable"
    m = _REQ_NAME.match(text)
    if not m:
        return None, "registry"
    return normalize(m.group(1)), "unverifiable" if " @ " in text else "registry"


def _from_pyproject(f: FileDiff, source: FileSource | None) -> list[Dep]:
    if source is None:
        removed = {normalize(m.group(1)) for _, t in f.removed if (m := re.match(r'^\s*"([A-Za-z0-9][\w.\-]*)', t))}
        return [Dep("pypi", normalize(m.group(1)), f.path, n, "registry")
                for n, t in f.added if (m := re.match(r'^\s*"([A-Za-z0-9][\w.\-]*)', t)) and normalize(m.group(1)) not in removed]
    head_text = source.read("head", f.path) or ""
    new = _pyproject_names(head_text) - _pyproject_names(source.read("base", f.old_path or f.path) or "")
    return [Dep("pypi", name, f.path, _line_of(head_text, name, pypi=True), "registry") for name in sorted(new, key=lambda x: _line_of(head_text, x, True) or 0)]


def _pyproject_names(text: str) -> set[str]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return set()
    proj = data.get("project", {})
    specs = list(proj.get("dependencies", []))
    for group in list(proj.get("optional-dependencies", {}).values()) + list(data.get("dependency-groups", {}).values()):
        specs += [s for s in group if isinstance(s, str)]
    return {n for s in specs if (n := _req(s)[0]) and _req(s)[1] == "registry"}


def _from_package_json(f: FileDiff, source: FileSource | None) -> list[Dep]:
    if source is None:
        removed = {m.group(1) for _, t in f.removed if (m := _JSON_DEP.match(t))}
        out = []
        for n, t in f.added:
            m = _JSON_DEP.match(t)
            if m and m.group(1) not in removed and m.group(1) not in _PKG_META_KEYS and (_SEMVERISH.match(m.group(2)) or m.group(2).startswith(_NON_REGISTRY)):
                kind = "unverifiable" if m.group(2).startswith(_NON_REGISTRY) else "registry"
                out.append(Dep("npm", m.group(1), f.path, n, kind))
        return out
    head_text = source.read("head", f.path) or "{}"
    head, base = _pkg_deps(head_text), _pkg_deps(source.read("base", f.old_path or f.path) or "{}")
    return [Dep("npm", name, f.path, _line_of(head_text, name, False),
                "unverifiable" if spec.startswith(_NON_REGISTRY) else "registry")
            for name, spec in head.items() if name not in base]


def _pkg_deps(text: str) -> dict[str, str]:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    out: dict[str, str] = {}
    for section in _PKG_SECTIONS:
        if isinstance(data.get(section), dict):
            out.update({k: str(v) for k, v in data[section].items()})
    return out


def _line_of(text: str, name: str, pypi: bool) -> int | None:
    for i, line in enumerate(text.splitlines(), start=1):
        hay = normalize(line) if pypi else line
        if (name in hay) if pypi else f'"{name}"' in hay:
            return i
    return None
