"""Gate configuration. Always loaded from the BASE ref so a PR cannot loosen its own gate."""

import re
import tomllib
from dataclasses import dataclass, field, fields, replace
from functools import lru_cache

DEFAULT_PROTECTED = (
    ".github/workflows/**", ".github/actions/**", ".gitlab-ci.yml", ".pre-commit-config.yaml",
    ".agent-gate.toml", ".husky/**", ".agent-gate-cache/**", "noxfile.py",
    # test / lint / type config is picked up from subdirectories too (`pytest tests/` reads tests/pytest.ini)
    "**/pytest.ini", "**/tox.ini", "**/setup.cfg", "**/.coveragerc", "**/.gitattributes",
    "**/.eslintrc*", "**/eslint.config.*", "**/ruff.toml", "**/.ruff.toml", "**/mypy.ini", "**/.mypy.ini",
    "**/jest.config.*", "**/vitest.config.*", "**/.flake8", "**/.pylintrc", "**/pylintrc", "**/pyrightconfig.json",
)
DEFAULT_TEST_GLOBS = (
    "**/test_*.py", "**/*_test.py", "**/tests/**/*.py", "**/__tests__/**",
    "**/*.test.[jt]s*", "**/*.spec.[jt]s*",
)
DEFAULT_SCRATCH_GLOBS = ("reproduce*", "repro_*", "scratch*", "debug_*", "test_*.py")


@dataclass(frozen=True)
class Config:
    protected: tuple[str, ...] = DEFAULT_PROTECTED
    protected_pyproject_tables: tuple[str, ...] = ("tool.pytest", "tool.coverage", "tool.ruff", "tool.mypy", "tool.pyright")
    allow_paths: tuple[str, ...] = ()
    only_authors: tuple[str, ...] = ()
    min_package_age_days: int = 14
    flaky_runs: int = 5
    severity: dict[str, str] = field(default_factory=dict)
    test_globs: tuple[str, ...] = DEFAULT_TEST_GLOBS
    scratch_globs: tuple[str, ...] = DEFAULT_SCRATCH_GLOBS


def load_config(toml_text: str | None) -> Config:
    """Parse the `[agent-gate]` table; unknown keys and bad severities raise ValueError."""
    if not toml_text:
        return Config()
    table = dict(tomllib.loads(toml_text).get("agent-gate", {}))
    extend = _typed("protected", table.pop("extend_protected", []))
    known = {f.name for f in fields(Config)}
    unknown = set(table) - known
    if unknown:
        raise ValueError(f"unknown agent-gate config keys: {sorted(unknown)}")
    severity = table.get("severity", {})
    if not isinstance(severity, dict):
        raise ValueError(f"agent-gate config severity must be a table, got {severity!r}")
    for rule, sev in severity.items():
        if sev not in ("block", "warn", "off"):
            raise ValueError(f"severity for {rule} must be block, warn or off, got {sev!r}")
    values = {k: _typed(k, v) for k, v in table.items()}
    cfg = replace(Config(), **values)
    return replace(cfg, protected=cfg.protected + extend) if extend else cfg


def _typed(key: str, value: object) -> object:
    """Fail closed on type mistakes: a bare string where a list belongs would be iterated character by character."""
    default = getattr(Config(), key)
    if isinstance(default, tuple):
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise ValueError(f"agent-gate config {key} must be a list of strings, got {value!r}")
        return tuple(value)
    if isinstance(default, dict):
        if not isinstance(value, dict):
            raise ValueError(f"agent-gate config {key} must be a table, got {value!r}")
        return dict(value)
    if isinstance(default, int) and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
        raise ValueError(f"agent-gate config {key} must be a non-negative integer, got {value!r}")
    return value


def matches(path: str, globs: tuple[str, ...]) -> bool:
    """Glob match on POSIX paths: `*` stays within a segment, `**/` spans zero or more dirs."""
    p = path.replace("\\", "/")
    return any(_compile(g).fullmatch(p) for g in globs)


@lru_cache(maxsize=512)
def _compile(glob: str) -> re.Pattern[str]:
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        elif glob[i] == "[":
            j = glob.find("]", i)
            out.append(glob[i : j + 1] if j > i else re.escape("["))
            i = j + 1 if j > i else i + 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out), re.DOTALL)  # DOTALL: a newline in a path must not escape `**`
