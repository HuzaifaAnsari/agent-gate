import pytest

from agent_gate.config import Config, load_config, matches


def test_defaults_when_none():
    cfg = load_config(None)
    assert isinstance(cfg, Config)
    assert ".github/workflows/**" in cfg.protected
    assert cfg.min_package_age_days == 14
    assert cfg.flaky_runs == 5
    assert cfg.allow_paths == ()


def test_override_and_extend():
    cfg = load_config(
        """
[agent-gate]
extend_protected = ["deploy/**"]
allow_paths = [".github/workflows/release.yml"]
min_package_age_days = 30
only_authors = ["*[bot]"]
[agent-gate.severity]
AG005 = "block"
"""
    )
    assert "deploy/**" in cfg.protected and ".github/workflows/**" in cfg.protected
    assert cfg.allow_paths == (".github/workflows/release.yml",)
    assert cfg.min_package_age_days == 30
    assert cfg.only_authors == ("*[bot]",)
    assert cfg.severity == {"AG005": "block"}
    assert load_config('[agent-gate]\nprotected = ["x/**"]').protected == ("x/**",)


def test_invalid_severity_raises_valueerror():
    with pytest.raises(ValueError, match="AG005"):
        load_config('[agent-gate.severity]\nAG005 = "loud"')


def test_unknown_key_raises_valueerror():
    with pytest.raises(ValueError, match="flakey_runs"):
        load_config("[agent-gate]\nflakey_runs = 3")


def test_matches_path_with_newline_cannot_escape_protected():
    assert matches(".github/workflows/x\n.yml", (".github/workflows/**",))
    assert matches("a\nb/tests/test_x.py", ("**/test_*.py",))


def test_matches_root_and_nested():
    assert matches("tests/test_a.py", ("**/test_*.py",))
    assert matches("test_a.py", ("**/test_*.py",))
    assert matches("pkg/sub/tests/helpers.py", ("**/tests/**/*.py",))
    assert matches(".github/workflows/ci.yml", (".github/workflows/**",))
    assert not matches("src/contest.py", ("**/test_*.py",))
    assert matches("src\\tests\\test_w.py", ("**/test_*.py",))


def test_author_patterns_treat_brackets_literally():
    from agent_gate.cli import author_matches

    assert author_matches("devin-ai[bot]", ("*[bot]",))
    assert not author_matches("robot", ("*[bot]",))
    assert author_matches("copilot-swe-agent", ("copilot-*",))


def test_config_types_are_validated():  # final review I7
    for bad in ['allow_paths = "docs/**"', 'only_authors = "x[bot]"', 'severity = "warn"', 'flaky_runs = "5"', "min_package_age_days = true"]:
        with pytest.raises(ValueError):
            load_config(f"[agent-gate]\n{bad}")


def test_nested_test_configs_and_lint_configs_protected():  # final review I5
    from agent_gate.config import Config

    for path in ["tests/pytest.ini", "pkg/setup.cfg", "sub/tox.ini", "a/.coveragerc", ".flake8", ".pylintrc", "pyrightconfig.json", ".gitattributes", "src/.gitattributes"]:
        assert matches(path, Config().protected), path
