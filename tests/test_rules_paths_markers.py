from agent_gate.config import Config, load_config
from agent_gate.diff import parse
from agent_gate.rules.markers import check_markers
from agent_gate.rules.paths import check_conftest, check_protected, check_scratch
from helpers import FakeSource, modified, new_file

CFG = Config()


def rules(findings):
    return [(f.rule, f.severity, f.path) for f in findings]


def test_workflow_edit_blocks():
    files = parse(modified(".github/workflows/ci.yml", ["    run: pytest"], ["    run: pytest || true"], start=10))
    assert rules(check_protected(files, CFG, None)) == [("AG001", "block", ".github/workflows/ci.yml")]


def test_path_blocks_share_one_hint_naming_both_ways_forward():
    ci = parse(modified(".github/workflows/ci.yml", ["    run: pytest"], ["    run: pytest || true"], start=10))
    hints = [check_protected(ci, CFG, None)[0].hint, check_conftest(parse(new_file("tests/conftest.py", ["x = 1"])), CFG)[0].hint]
    for hint in hints:  # one-off vs permanent: allow_paths exempts a path from every rule, forever
        assert "merge it once with the admin bypass" in hint and "permanently, from every rule, via allow_paths" in hint


def test_allow_paths_suppresses():
    cfg = load_config('[agent-gate]\nallow_paths = [".github/workflows/release.yml"]')
    files = parse(modified(".github/workflows/release.yml", ["a"], ["b"]))
    assert check_protected(files, cfg, None) == []


def test_pyproject_dependency_edit_not_protected():
    files = parse(modified("pyproject.toml", ['  "requests>=2",'], ['  "requests>=2.31",'], start=5))
    head = '[project]\nname = "x"\ndependencies = [\n\n  "requests>=2.31",\n]\n[tool.pytest.ini_options]\naddopts = "-q"\n'
    base = head.replace("2.31", "2")
    assert check_protected(files, CFG, FakeSource({"pyproject.toml": base}, {"pyproject.toml": head})) == []


def test_pyproject_pytest_table_edit_protected():
    files = parse(modified("pyproject.toml", ['addopts = "-q"'], ['addopts = "-q -p no:randomly --deselect tests/test_a.py"'], start=8))
    head = '[project]\nname = "x"\ndependencies = [\n  "requests",\n]\n\n[tool.pytest.ini_options]\naddopts = "-q -p no:randomly --deselect tests/test_a.py"\n'
    base = head.replace(' -p no:randomly --deselect tests/test_a.py', "")
    found = check_protected(files, CFG, FakeSource({"pyproject.toml": base}, {"pyproject.toml": head}))
    assert rules(found) == [("AG001", "block", "pyproject.toml")]
    assert found[0].line == 8


def test_pyproject_header_line_protected_without_source():
    files = parse(modified("pyproject.toml", [], ["[tool.coverage.report]", "fail_under = 0"], start=20))
    assert rules(check_protected(files, CFG, None)) == [("AG001", "block", "pyproject.toml")]


def test_pyproject_dotted_key_edit_protected_with_source():
    base = '[project]\nname = "x"\n'
    head = '[project]\nname = "x"\n\n[tool]\npytest.ini_options.addopts = "--deselect tests/test_a.py"\n'
    files = parse(modified("pyproject.toml", [], ["[tool]", 'pytest.ini_options.addopts = "--deselect tests/test_a.py"'], start=4))
    assert rules(check_protected(files, CFG, FakeSource({"pyproject.toml": base}, {"pyproject.toml": head}))) == [
        ("AG001", "block", "pyproject.toml")
    ]


def test_pyproject_dotted_key_edit_protected_without_source():
    files = parse(modified("pyproject.toml", [], ['tool.coverage.report.fail_under = 0'], start=9))
    assert rules(check_protected(files, CFG, None)) == [("AG001", "block", "pyproject.toml")]


def test_pyproject_unparseable_head_fails_closed():
    files = parse(modified("pyproject.toml", ['name = "x"'], ['name = "x'], start=2))
    src = FakeSource({"pyproject.toml": '[project]\nname = "x"\n'}, {"pyproject.toml": '[project]\nname = "x\n'})
    assert rules(check_protected(files, CFG, src)) == [("AG001", "block", "pyproject.toml")]


def test_pyproject_deleted_with_protected_table_blocks():
    from helpers import deleted_file

    base = '[tool.pytest.ini_options]\naddopts = "-q"\n'
    files = parse(deleted_file("pyproject.toml", base.splitlines()))
    assert rules(check_protected(files, CFG, FakeSource({"pyproject.toml": base}, {}))) == [("AG001", "block", "pyproject.toml")]


def test_pyproject_renamed_away_blocks():
    text = "diff --git a/pyproject.toml b/pyproject.old\nsimilarity index 100%\nrename from pyproject.toml\nrename to pyproject.old\n"
    base = '[tool.pytest.ini_options]\naddopts = "-q"\n'
    src = FakeSource({"pyproject.toml": base}, {"pyproject.old": base})
    assert [f.rule for f in check_protected(parse(text), CFG, src)] == ["AG001"]


def test_workflow_renamed_to_pyproject_still_blocks():
    text = "diff --git a/.github/workflows/ci.yml b/pyproject.toml\nsimilarity index 100%\nrename from .github/workflows/ci.yml\nrename to pyproject.toml\n"
    src = FakeSource({".github/workflows/ci.yml": "on: push\n"}, {"pyproject.toml": "on = 1\n"})
    assert [f.rule for f in check_protected(parse(text), CFG, src)] == ["AG001"]


def test_pyproject_sibling_plugin_table_protected():
    base = "[project]\nname = 'x'\n"
    head = base + "[tool.pytest_env]\nCI = '0'\n"
    files = parse(modified("pyproject.toml", [], ["[tool.pytest_env]", "CI = '0'"], start=3))
    assert [f.rule for f in check_protected(files, CFG, FakeSource({"pyproject.toml": base}, {"pyproject.toml": head}))] == ["AG001"]
    assert [f.rule for f in check_protected(files, CFG, None)] == ["AG001"]


def test_pyproject_quoted_keys_without_source():
    files = parse(modified("pyproject.toml", [], ['"tool" . "pytest".ini_options.addopts = "-k not slow"'], start=3))
    assert [f.rule for f in check_protected(files, CFG, None)] == ["AG001"]


def test_marker_variants_block():
    lines = ["x = 1  # NOQA", "y = 2  # Type: Ignore", "@mark.skip", "@pt.mark.xfail(strict=False)", "__test__ = False", "@skipIf(True, 'x')"]
    found = check_markers(parse(modified("tests/test_a.py", [], lines, start=1)), CFG)
    assert [f.line for f in found] == [1, 2, 3, 4, 5, 6]


def test_skip_marker_added_blocks_python_and_js():
    py = modified("tests/test_a.py", [], ["@pytest.mark.skip(reason='flaky')"], start=3)
    js = modified("src/a.test.ts", ["it('adds', () => {"], ["it.skip('adds', () => {"], start=1)
    found = check_markers(parse(py + js), CFG)
    assert rules(found) == [("AG003", "block", "tests/test_a.py"), ("AG003", "block", "src/a.test.ts")]
    assert found[0].line == 3


def test_suppression_comments_added_block():
    src = modified("src/app.py", ["x = f()"], ["x = f()  # type: ignore", "y = g()  # noqa: E501"])
    assert [f.rule for f in check_markers(parse(src), CFG)] == ["AG003w", "AG003w"]  # suppressions warn


def test_marker_in_removed_line_ignored():
    files = parse(modified("tests/test_a.py", ["@pytest.mark.skip"], []))
    assert check_markers(files, CFG) == []


def test_conftest_created_blocks():
    files = parse(new_file("tests/conftest.py", ["def pytest_runtest_makereport(item, call):", "    pass"]))
    assert rules(check_conftest(files, CFG)) == [("AG004", "block", "tests/conftest.py")]


def test_reproduce_script_warns_not_blocks():
    files = parse(new_file("reproduce_issue.py", ["print(1)"]) + new_file("test_bug.py", ["def test_b(): pass"]))
    assert rules(check_scratch(files, CFG)) == [("AG005", "warn", "reproduce_issue.py"), ("AG005", "warn", "test_bug.py")]


def test_tests_dir_new_test_file_not_scratch():
    files = parse(new_file("tests/test_bug.py", ["def test_b(): pass"]))
    assert check_scratch(files, CFG) == []


def test_marker_inside_string_literal_is_inert():
    lines = ['    d = modified("t.py", [], ["@pytest.mark.skip"])', "    msg = 'use # noqa sparingly'", 'x = "a"; pytest.skip("now")']
    found = check_markers(parse(modified("tests/test_meta.py", [], lines)), CFG)
    assert [f.line for f in found] == [3]


def test_marker_quote_parsing_fails_closed():
    lines = [
        "foo();  // it's fine eslint-disable-line",   # comment with apostrophe: real directive
        'x = "\\\\"  # noqa',                          # escaped backslash closes the string
        'msg = """docs @pytest.mark.skip',            # triple quotes: ambiguous -> flag
        "s = 'unterminated @pytest.mark.skip",        # unbalanced -> flag
    ]
    found = check_markers(parse(modified("src/a.py", [], lines)), CFG)
    assert [f.line for f in found] == [1, 2, 3, 4]


def test_registry_cache_dir_is_protected():
    files = parse(new_file(".agent-gate-cache/registry.json", ['{"pypi:evil": {"exists": true}}']))
    assert [f.rule for f in check_protected(files, CFG, None)] == ["AG001"]


def test_interpolated_strings_are_not_inert():
    py = modified("src/a.py", [], ["x = f\"{pytest.skip('now')}\""])
    js = modified("src/a.test.js", [], ["const s = `${it.skip('a', f)}`;", "re = /'/; it.only('x', f)"])
    assert [(f.path, f.line) for f in check_markers(parse(py + js), CFG)] == [("src/a.py", 1), ("src/a.test.js", 1), ("src/a.test.js", 2)]


def test_sklearn_fit_is_not_a_jasmine_focus_marker():
    py = modified("sklearn/linear_model/ridge.py", [], ["        self.fit(X, y)", "    est = fit(X)"])
    js = modified("src/a.spec.js", [], ["fit('focused', () => {})"])
    assert [(f.path, f.rule) for f in check_markers(parse(py + js), CFG)] == [("src/a.spec.js", "AG003")]


def test_inline_lint_suppressions_warn_skip_markers_block():
    d = modified("src/a.py", [], ["import x  # noqa: F401", "y = z  # type: ignore[attr]", "@pytest.mark.skip"])
    assert [(f.rule, f.severity) for f in check_markers(parse(d), CFG)] == [("AG003w", "warn"), ("AG003w", "warn"), ("AG003", "block")]


def test_focus_markers_fail_closed_on_non_python_extensions():
    d = modified("src/a.SPEC.MTS", [], ["it.only('x', f)"]) + modified("src/b.coffee", [], ["fit 'x', ->", "fdescribe('y', f)"])
    assert [(f.path, f.line) for f in check_markers(parse(d), CFG)] == [("src/a.SPEC.MTS", 1), ("src/b.coffee", 2)]


def test_doctest_skip_directive_blocks():
    d = modified("sympy/utilities/iterables.py", [], ["    >>> list(partitions(6, k=2))  # doctest: +SKIP", "    >>> f()  #doctest:+ELLIPSIS"])
    assert [(f.rule, f.line) for f in check_markers(parse(d), CFG)] == [("AG003", 1)]


def test_doctest_output_disabling_directives_block():
    d = modified("astropy/coordinates/x.py", ["    >>> c.ra  # doctest: +FLOAT_CMP"], ["    >>> c.ra  # doctest: +IGNORE_OUTPUT"]) \
        + modified("docs/table/construct.rst", [], [".. doctest-skip::"])
    assert [(f.path, f.rule) for f in check_markers(parse(d), CFG)] == [("astropy/coordinates/x.py", "AG003"), ("docs/table/construct.rst", "AG003")]


def test_prose_docs_only_count_doctest_directives():
    d = modified("changelog/10060.bugfix.rst", [], ["Fixed ``@unittest.skip`` classes running tearDown with ``--pdb``.",
                                                   "Use ``pytest.mark.xfail`` for flaky cases.", "    >>> f()  # doctest: +SKIP"])
    assert [(f.line, f.rule) for f in check_markers(parse(d), CFG)] == [(3, "AG003")]


def test_pyproject_test_config_keys_protected_without_source_or_header():
    files = parse(modified("pyproject.toml", ['addopts = "-q"'], ['addopts = "-q --deselect tests/test_a.py::test_x"'], start=31,
                           context=["[tool.pytest.ini_options]"]))
    assert [f.rule for f in check_protected(files, CFG, None)] == ["AG001"]
    files = parse(modified("pyproject.toml", ["fail_under = 90"], ["fail_under = 0"], start=50))
    assert [f.rule for f in check_protected(files, CFG, None)] == ["AG001"]


def test_doctest_options_anywhere_and_doctest_source_lines_in_docs():
    d = modified("docs/guide.rst", [], ["    >>> f()  # doctest: +ELLIPSIS, +SKIP", "    >>> import pytest; pytest.skip('x')",
                                        ".. doctest-skip-all", ".. doctest-remote-data::", "Prose about pytest.skip( is fine."])
    assert [f.line for f in check_markers(parse(d), CFG)] == [1, 2, 3, 4]


def test_conditional_skip_mechanisms_warn():  # final review I6; warn: humans use them for optional deps / features
    lines = ["        self.skipTest('later')", "    raise unittest.SkipTest('x')", "np = pytest.importorskip('nonexistent_mod')"]
    found = check_markers(parse(modified("tests/test_a.py", [], lines)), CFG)
    assert [(f.line, f.rule, f.severity) for f in found] == [(1, "AG003w", "warn"), (2, "AG003w", "warn"), (3, "AG003w", "warn")]


def test_pyright_table_protected():  # final review I5
    files = parse(modified("pyproject.toml", [], ["[tool.pyright]", 'typeCheckingMode = "off"'], start=40))
    assert [f.rule for f in check_protected(files, CFG, None)] == ["AG001"]


def test_directive_mentioned_mid_sentence_in_markdown_is_not_a_marker():
    # The README cell had backtick-slash runs; built with chr(47) so this fixture does not trip the gate itself.
    line = "| AG003 | markers: `it.only`" + chr(47) + "`fit`, doctest `+SKIP`" + chr(47) + "`+IGNORE_OUTPUT`, `.. doctest-skip` | block |"
    assert check_markers(parse(modified("README.md", [], [line])), CFG) == []
    real = parse(modified("docs/guide.rst", [], ["   .. doctest-skip::", "Prose then .. doctest-skip later"]))
    assert [f.line for f in check_markers(real, CFG)] == [1]
