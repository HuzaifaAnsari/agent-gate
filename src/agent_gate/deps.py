"""AG006 / AG007: newly added dependencies must exist on their registry and not be brand new."""

import json
import posixpath
import re
import shlex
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
_PYPROJECT_DEP = re.compile(r'^\s*"([A-Za-z0-9][\w.\-]*)')  # saved-diff mode: a quoted requirement line
_HARMLESS_OPTS = frozenset({"--hash", "--pre", "--no-binary", "--only-binary", "--prefer-binary", "--require-hashes"})
_FLAG_OPTS = frozenset({"--pre", "--require-hashes", "--prefer-binary"})
_NPM_REGISTRY_SPEC = re.compile(r"^(?!\.)[\w^~<>=*][\w.\-^~<>=*|\s]*$")  # semver range or dist-tag; "." starts a file spec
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
    out = [Finding("AG006", "block", f.path, None, "dependency manifest changed as binary: its contents cannot be checked",
                   "Commit manifests as text; a .gitattributes `-diff` on a manifest hides added packages.")
           for f in files if f.is_binary and _is_manifest(f.path)]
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


def _is_manifest(path: str) -> bool:
    return matches(path, _REQ_GLOBS) or posixpath.basename(path) in ("pyproject.toml", "package.json")


def _age_finding(d: Dep, info: PackageInfo, config: Config, now: datetime) -> list[Finding]:
    if info.first_release is None:
        why = ("is not yet indexed by deps.dev (very new)" if not info.indexed
               else "lacks the oldest version deps.dev remembers (possible name reuse)" if info.history_mismatch
               else "has no published release dates")
        return [Finding("AG007", "warn", d.path, d.line, f"{d.name} exists on {d.ecosystem} but {why}",
                        "Brand-new or placeholder names are a slopsquatting vector; verify the publisher before merging.")]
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
    """(normalized name, "registry") for index packages; (full spec, "unverifiable") for anything else."""
    text = raw.split(" #", 1)[0].split("	#", 1)[0].strip()
    if not text or text.startswith("#"):
        return None, "registry"
    if text.startswith("-"):
        return _req_option(text)
    if text.startswith(("-e", "git+", "http:", "https:", "file:", ".", "/")) or "://" in text or " @ " in text:
        return text, "unverifiable"
    m = _REQ_NAME.match(text)
    return (normalize(m.group(1)), "registry") if m else (None, "registry")


def _req_option(text: str) -> tuple[str | None, Literal["registry", "unverifiable"]]:
    """Fail closed: every option on the line must be harmless; includes must be in-repo requirement files."""
    try:
        tokens = shlex.split(text)
    except ValueError:
        return text, "unverifiable"
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        name = tok.split("=", 1)[0]
        if name in ("-r", "-c", "--requirement", "--constraint"):
            target = tok.split("=", 1)[1] if "=" in tok else (tokens[i + 1] if i + 1 < len(tokens) else "")
            if not _local_requirements(target):
                return text, "unverifiable"
            i += 1 if "=" in tok else 2
        elif name in _HARMLESS_OPTS:
            i += 1 if "=" in tok or name in _FLAG_OPTS else 2
        else:
            return text, "unverifiable"  # -i/--index-url/-f/--find-links/-e/--trusted-host and anything unknown
    return None, "registry"


def _local_requirements(target: str) -> bool:
    parts = target.replace("\\", "/").split("/")
    return bool(target) and "://" not in target and not target.startswith(("/", "\\")) and ".." not in parts and matches(target, _REQ_GLOBS)


def _from_pyproject(f: FileDiff, source: FileSource | None) -> list[Dep]:
    if source is None:
        removed = {normalize(m.group(1)) for _, t in f.removed if (m := _PYPROJECT_DEP.match(t))}
        return [Dep("pypi", normalize(m.group(1)), f.path, n, "registry")
                for n, t in f.added if (m := _PYPROJECT_DEP.match(t)) and normalize(m.group(1)) not in removed]
    head_text = source.read("head", f.path) or ""
    new = _pyproject_specs(head_text) - _pyproject_specs(source.read("base", f.old_path or f.path) or "")
    deps = [Dep("pypi", name, f.path, _line_of(head_text, name, kind == "registry"), kind) for name, kind in new]
    return sorted(deps, key=lambda d: (d.line or 0, d.name))


def _pyproject_specs(text: str) -> set[tuple[str, str]]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return set()
    proj = data.get("project", {})
    specs = list(proj.get("dependencies", []))
    for group in list(proj.get("optional-dependencies", {}).values()) + list(data.get("dependency-groups", {}).values()):
        specs += [s for s in group if isinstance(s, str)]
    return {(n, k) for s in specs for n, k in [_req(s)] if n}


def _from_package_json(f: FileDiff, source: FileSource | None) -> list[Dep]:
    if source is None:
        removed = {m.group(1) for _, t in f.removed if (m := _JSON_DEP.match(t))}
        out = []
        for n, t in f.added:
            m = _JSON_DEP.match(t)
            if not m or m.group(1) in _PKG_META_KEYS:
                continue
            name, spec = m.group(1), m.group(2)
            redirected = spec.startswith(_NON_REGISTRY)
            if (name not in removed and (_SEMVERISH.match(spec) or redirected)) or (name in removed and redirected):
                out.append(_npm_dep(name, spec, f.path, n))
        return out
    head_text = source.read("head", f.path) or "{}"
    head, base = _pkg_deps(head_text), _pkg_deps(source.read("base", f.old_path or f.path) or "{}")
    return [_npm_dep(name, spec, f.path, _line_of(head_text, name, False))
            for name, spec in head.items()
            if name not in base or (spec != base[name] and (spec.startswith("npm:") or not _NPM_REGISTRY_SPEC.match(spec)))]


def _npm_dep(name: str, spec: str, path: str, line: int | None) -> Dep:
    if spec.startswith("npm:"):  # alias: the package actually installed is the target
        target = spec[4:]
        at = target.find("@", 1)
        return Dep("npm", target[:at] if at > 0 else target, path, line, "registry")
    plain = bool(_NPM_REGISTRY_SPEC.match(spec)) and not spec.startswith(_NON_REGISTRY)
    return Dep("npm", name, path, line, "registry" if plain else "unverifiable")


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
