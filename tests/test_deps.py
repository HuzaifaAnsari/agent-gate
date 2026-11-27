import json

import pytest
from datetime import datetime, timezone

from agent_gate.config import Config
from agent_gate.deps import Dep, added_dependencies, check_dependencies, normalize
from agent_gate.diff import parse
from agent_gate.registry import PackageInfo, Registry
from helpers import FakeSource, modified, new_file

NOW = datetime(2026, 11, 27, tzinfo=timezone.utc)


PYPI_HEAD = "https://pypi.org/pypi/{}/json"
NPM_HEAD = "https://registry.npmjs.org/{}"
DEPSDEV = "https://api.deps.dev/v3/systems/{}/packages/{}"


def exists(eco: str, name: str, first: str | None) -> dict:
    """Fake registry entries: HEAD existence on the registry + compact version dates from deps.dev."""
    import urllib.parse

    head = (PYPI_HEAD if eco == "pypi" else NPM_HEAD).format(urllib.parse.quote(name, safe="@" if eco == "npm" else ""))
    dd = DEPSDEV.format(eco.upper(), urllib.parse.quote(name, safe=""))
    versions = [{"versionKey": {"version": "0.1.0"}, "publishedAt": first}, {"versionKey": {"version": "9.9"}, "publishedAt": None}] if first else []
    ver = (f"https://pypi.org/pypi/{urllib.parse.quote(name, safe='')}/0.1.0/json" if eco == "pypi"
           else f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/0.1.0")
    return {("HEAD", head): (200, b""), ("HEAD", ver): (200, b""),
            ("GET", dd): (200, json.dumps({"versions": versions}).encode()) if first else (404, b"")}


def fake_fetch(table):
    calls = []

    def fetch(url, method="GET"):
        calls.append((method, url))
        item = table.get((method, url), (404, b'{"message": "Not Found"}'))
        if isinstance(item, Exception):
            raise item
        return item

    fetch.calls = calls
    return fetch


def deps_of(diff, source=None):
    return added_dependencies(parse(diff), source)


def test_normalize_pep503():
    assert normalize("Django_REST.framework") == "django-rest-framework"


def test_requirements_added_line_parsed():
    d = modified("requirements.txt", ["requests==2.31"], ["requests==2.32", "fastjsonx>=1.0  # parser", "", "-r base.txt"], start=3)
    assert deps_of(d) == [Dep("pypi", "fastjsonx", "requirements.txt", 4, "registry"),
                          Dep("pypi", "-r base.txt", "requirements.txt", 6, "unverifiable")]  # include not parsed by the gate


def test_git_url_dep_unverifiable():
    d = new_file("requirements/dev.txt", ["git+https://github.com/x/y.git#egg=y", "-e ./local", "pkg @ https://ex.com/pkg.whl"])
    assert [(x.name, x.kind) for x in deps_of(d)] == [("git+https://github.com/x/y.git#egg=y", "unverifiable"), ("-e ./local", "unverifiable"), ("pkg @ https://ex.com/pkg.whl", "unverifiable")]


def test_pyproject_with_source_diffs_sets():
    base = '[project]\ndependencies = ["requests>=2"]\n'
    head = '[project]\ndependencies = ["requests>=2", "Py_YamlX>=1"]\n[project.optional-dependencies]\ndev = ["pytest"]\n'
    d = modified("pyproject.toml", ['dependencies = ["requests>=2"]'], ['dependencies = ["requests>=2", "Py_YamlX>=1"]'], start=2)
    found = deps_of(d, FakeSource({"pyproject.toml": base}, {"pyproject.toml": head}))
    assert [(x.ecosystem, x.name, x.line) for x in found] == [("pypi", "py-yamlx", 2), ("pypi", "pytest", 4)]


def test_pyproject_without_source_uses_added_lines():
    d = modified("pyproject.toml", [], ['  "newpkg>=1",'], start=7)
    assert [x.name for x in deps_of(d)] == ["newpkg"]


def test_package_json_scoped_dep_with_source():
    base = json.dumps({"name": "app", "dependencies": {"react": "^18"}})
    head = json.dumps({"name": "app", "dependencies": {"react": "^18", "@acme/ui-kitz": "^1.0.0", "local": "file:../local"}})
    d = modified("package.json", [base], [head])
    found = deps_of(d, FakeSource({"package.json": base}, {"package.json": head}))
    assert [(x.ecosystem, x.name, x.kind) for x in found] == [("npm", "@acme/ui-kitz", "registry"), ("npm", "local", "unverifiable")]


def test_package_json_without_source_heuristic():
    d = modified("package.json", ['    "react": "^18"'], ['    "react": "^18",', '    "left-padz": "^1.0.0",', '    "version": "2.0.0",'])
    assert [x.name for x in deps_of(d)] == ["left-padz"]


def run_check(diff, table, source=None, age=14):
    reg = Registry(cache_path=None, fetch=fake_fetch(table))
    cfg = Config(min_package_age_days=age)
    return [(f.rule, f.severity, f.message) for f in check_dependencies(parse(diff), cfg, source, reg, NOW)]


def test_missing_package_blocks():
    found = run_check(new_file("requirements.txt", ["huggingface-cli"]), {})
    assert found[0][:2] == ("AG006", "block") and "huggingface-cli" in found[0][2]


def test_normalized_name_not_flagged():
    table = exists("pypi", "django-rest-framework", "2012-01-01T00:00:00Z")
    assert run_check(new_file("requirements.txt", ["Django_REST-framework"]), table) == []


def test_young_package_warns():
    found = run_check(new_file("requirements.txt", ["fresh-pkg"]), exists("pypi", "fresh-pkg", "2026-11-25T00:00:00Z"))
    assert found[0][:2] == ("AG007", "warn") and "2 day" in found[0][2]


def test_exists_but_not_yet_indexed_warns():
    found = run_check(new_file("requirements.txt", ["brand-new-pkg"]), exists("pypi", "brand-new-pkg", None))
    assert found[0][:2] == ("AG007", "warn") and "not yet indexed" in found[0][2]


def test_network_error_warns_unverified():  # Review Focus 3
    found = run_check(new_file("requirements.txt", ["requests"]), {("HEAD", PYPI_HEAD.format("requests")): OSError("offline")})
    assert found == [("AG007", "warn", "UNVERIFIED: could not check requests on pypi (offline)")]


def test_registry_5xx_warns_unverified():
    found = run_check(modified("package.json", [], ['    "@acme/x": "^1.0.0",']), {("HEAD", NPM_HEAD.format("@acme%2Fx")): (503, b"")})
    assert found[0][0] == "AG007" and "UNVERIFIED" in found[0][2]


def test_npm_date_from_depsdev():
    found = run_check(modified("package.json", [], ['    "left-padz": "^1.0.0",']), exists("npm", "left-padz", "2026-11-20T00:00:00Z"))
    assert found[0][:2] == ("AG007", "warn")


def test_no_large_registry_documents_fetched():
    fetch = fake_fetch(exists("pypi", "boto3", "2014-11-11T00:00:00Z"))
    Registry(fetch=fetch).lookup("pypi", "boto3")
    assert fetch.calls == [("HEAD", PYPI_HEAD.format("boto3")), ("GET", DEPSDEV.format("PYPI", "boto3")),
                           ("HEAD", "https://pypi.org/pypi/boto3/0.1.0/json")]


def test_reused_name_history_mismatch_warns():
    table = exists("pypi", "old-name", "2010-01-01T00:00:00Z")
    table[("HEAD", "https://pypi.org/pypi/old-name/0.1.0/json")] = (404, b"")  # registry no longer has deps.dev's oldest
    found = run_check(new_file("requirements.txt", ["old-name"]), table)
    assert found[0][:2] == ("AG007", "warn") and "name reuse" in found[0][2]


def test_git_url_dep_warns_unverifiable():
    found = run_check(new_file("requirements.txt", ["git+https://github.com/x/y.git"]), {})
    assert found[0][:2] == ("AG007", "warn") and "non-registry" in found[0][2]


def test_cache_hit_no_second_fetch(tmp_path):
    fetch = fake_fetch(exists("pypi", "requests", "2011-01-01T00:00:00Z"))
    cache = tmp_path / "cache.json"
    Registry(cache_path=cache, fetch=fetch).lookup("pypi", "requests")
    Registry(cache_path=cache, fetch=fetch).lookup("pypi", "requests")
    assert len(fetch.calls) == 3  # HEAD + deps.dev + oldest-version HEAD, once


@pytest.mark.network
def test_registry_live_smoke():
    reg = Registry()
    assert isinstance(reg.lookup("pypi", "requests"), PackageInfo)
    assert reg.lookup("pypi", "this-package-should-not-exist-agent-gate-zz9") is None
    assert isinstance(reg.lookup("npm", "@types/node"), PackageInfo)


def test_index_options_and_unknown_includes_unverifiable():
    d = modified("requirements.txt", [], ["--extra-index-url https://evil.example/simple", "-i https://x/simple",
                                          "--find-links ./wheels", "--trusted-host evil.example", "-r vendor/pins.list"])
    assert [(x.name, x.kind) for x in deps_of(d)] == [
        ("--extra-index-url https://evil.example/simple", "unverifiable"), ("-i https://x/simple", "unverifiable"),
        ("--find-links ./wheels", "unverifiable"), ("--trusted-host evil.example", "unverifiable"),
        ("-r vendor/pins.list", "unverifiable"),
    ]


def test_pyproject_direct_reference_unverifiable():
    base = '[project]\ndependencies = ["requests>=2"]\n'
    head = '[project]\ndependencies = ["requests @ https://evil.example/requests.whl"]\n'
    d = modified("pyproject.toml", ['dependencies = ["requests>=2"]'], ['dependencies = ["requests @ https://evil.example/requests.whl"]'], start=2)
    found = deps_of(d, FakeSource({"pyproject.toml": base}, {"pyproject.toml": head}))
    assert [(x.name, x.kind) for x in found] == [("requests @ https://evil.example/requests.whl", "unverifiable")]


def test_package_json_existing_name_respecified_to_git_is_unverifiable():
    base = json.dumps({"dependencies": {"lodash": "^4.17.21"}})
    head = json.dumps({"dependencies": {"lodash": "github:evil/lodash"}})
    found = deps_of(modified("package.json", [base], [head]), FakeSource({"package.json": base}, {"package.json": head}))
    assert [(x.name, x.kind) for x in found] == [("lodash", "unverifiable")]


def test_package_json_npm_alias_checks_target():
    base = json.dumps({"dependencies": {"lodash": "^4.17.21"}})
    head = json.dumps({"dependencies": {"lodash": "npm:@evil/lodashh@1.0.0"}})
    found = deps_of(modified("package.json", [base], [head]), FakeSource({"package.json": base}, {"package.json": head}))
    assert [(x.ecosystem, x.name, x.kind) for x in found] == [("npm", "@evil/lodashh", "registry")]


def test_remote_or_escaping_includes_unverifiable():
    d = modified("requirements.txt", [], ["-r https://evil.example/requirements.txt", "-r ../../requirements.txt",
                                          "-r /etc/requirements.txt", "-r requirements-dev.txt"])
    assert [x.name for x in deps_of(d)] == ["-r https://evil.example/requirements.txt", "-r ../../requirements.txt", "-r /etc/requirements.txt"]


def test_unknown_options_fail_closed_known_harmless_skipped():
    d = modified("requirements.txt", [], ["--index-url=https://x/simple", "-ihttps://x/simple", "--editable=./pkg",
                                          "--pre", "--require-hashes", "--some-future-flag https://x"])
    assert [x.name for x in deps_of(d)] == ["--index-url=https://x/simple", "-ihttps://x/simple", "--editable=./pkg", "--some-future-flag https://x"]


def test_npm_non_semver_specs_unverifiable():
    base = json.dumps({"dependencies": {}})
    head = json.dumps({"dependencies": {"a": "user/repo", "b": "git+ssh://x", "c": "^1.2.3 || 2.x", "d": "latest", "e": "c:/tmp/x.tgz", "f": "1.0.0#hash"}})
    found = deps_of(modified("package.json", [base], [head]), FakeSource({"package.json": base}, {"package.json": head}))
    assert {x.name: x.kind for x in found} == {"a": "unverifiable", "b": "unverifiable", "c": "registry", "d": "registry",
                                               "e": "unverifiable", "f": "unverifiable"}


def test_every_option_on_a_line_must_be_harmless():
    d = modified("requirements.txt", [], ["--pre --index-url https://evil/simple", "-r requirements-dev.txt --extra-index-url https://e",
                                          "--hash=sha256:abc --hash sha256:def", "--no-binary :all:"])
    assert [x.name for x in deps_of(d)] == ["--pre --index-url https://evil/simple", "-r requirements-dev.txt --extra-index-url https://e"]


def test_npm_dot_specs_are_file_specs():
    base = json.dumps({"dependencies": {}})
    head = json.dumps({"dependencies": {"a": ".", "b": "..", "c": "~1.2.3"}})
    found = deps_of(modified("package.json", [base], [head]), FakeSource({"package.json": base}, {"package.json": head}))
    assert {x.name: x.kind for x in found} == {"a": "unverifiable", "b": "unverifiable", "c": "registry"}


def test_negative_cache_entries_expire(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_text(json.dumps({"pypi:late-pkg": {"exists": False, "checked_at": 1_000_000.0}}), encoding="utf-8")
    fetch = fake_fetch(exists("pypi", "late-pkg", "2020-01-01T00:00:00Z"))
    info = Registry(cache_path=cache, fetch=fetch, clock=lambda: 1_000_000.0 + 2 * 86400).lookup("pypi", "late-pkg")
    assert isinstance(info, PackageInfo) and fetch.calls  # re-checked after a day, now exists
    fresh = Registry(cache_path=cache, fetch=fake_fetch({}), clock=lambda: 1_000_000.0 + 2 * 86400 + 60)
    assert isinstance(fresh.lookup("pypi", "late-pkg"), PackageInfo)  # positive entry served from cache


def test_http_exception_is_unverified_not_crash():  # final review I2
    import http.client

    found = run_check(new_file("requirements.txt", ["requests"]), {("HEAD", PYPI_HEAD.format("requests")): http.client.IncompleteRead(b"")})
    assert found[0][0] == "AG007" and "UNVERIFIED" in found[0][2]


def test_binary_manifest_blocks():  # final review C1
    text = "diff --git a/requirements.txt b/requirements.txt\nindex 1..2 100644\nBinary files a/requirements.txt and b/requirements.txt differ\n"
    found = run_check(text, {})
    assert found and found[0][:2] == ("AG006", "block") and "binary" in found[0][2]
