from agent_gate.config import Config
from agent_gate.diff import parse
from agent_gate.rules.tests_weakened import check_tests_weakened
from helpers import deleted_file, modified

CFG = Config()


def run(diff):
    return [(f.rule, f.severity, f.line) for f in check_tests_weakened(parse(diff), CFG)]


def test_added_test_in_existing_file_ok():
    # The SWE-bench test_patch shape: new test appended to an existing file.
    d = modified("tests/test_api.py", [], ["", "def test_new_case():", "    assert api.get(2) == 4"], start=40, context=["    assert x"])
    assert run(d) == []


def test_deleted_test_file_blocks():
    assert run(deleted_file("tests/test_old.py", ["def test_y():", "    assert 2"])) == [("AG002", "block", None)]


def test_deleted_test_function_blocks():
    d = modified("tests/test_api.py", ["def test_edge():", "    assert api.get(0) == 0"], [], start=12)
    assert run(d) == [("AG002", "block", 12)]


def test_renamed_test_function_same_asserts_ok():
    d = modified("tests/test_api.py", ["def test_edge():"], ["def test_edge_zero():"], start=12)
    assert run(d) == []


def test_function_moved_within_file_not_deleted():
    removed = modified("tests/test_api.py", ["def test_edge():", "    assert f(0) == 0"], [], start=5)
    added = modified("tests/test_api.py", [], ["def test_edge():", "    assert f(0) == 0"], start=30)
    combined = removed + added.split("\n", 3)[3]  # same file, second hunk
    assert run(combined) == []


def test_net_assert_loss_blocks():
    d = modified("tests/test_api.py", ["    assert a == 1", "    assert b == 2"], ["    assert a == 1"], start=8)
    assert run(d) == [("AG002", "block", 9)]  # line of the assertion actually dropped


def test_expected_value_changed_warns():
    d = modified("tests/test_api.py", ["    assert total(3) == 30"], ["    assert total(3) == 31"], start=9)
    assert run(d) == [("AG002w", "warn", 9)]


def test_assert_loosened_to_truthy_warns():
    d = modified("tests/test_api.py", ["    self.assertEqual(r.status, 200)"], ["    self.assertTrue(r)"], start=3)
    assert run(d) == [("AG002w", "warn", 3)]


def test_js_expect_removed_blocks():
    d = modified("src/sum.test.ts", ["  expect(sum(1, 2)).toBe(3);"], [], start=4)
    assert run(d) == [("AG002", "block", 4)]


def test_test_file_renamed_out_of_test_paths_blocks():
    text = "diff --git a/tests/test_a.py b/tests/a_helpers.txt\nsimilarity index 100%\nrename from tests/test_a.py\nrename to tests/a_helpers.txt\n"
    assert run(text) == [("AG002", "block", None)]


def test_commented_name_does_not_count_as_readded():
    d = modified("tests/test_api.py", ["def test_edge():", "    assert f(0) == 0"], ["# def test_edge():", "#     assert f(0) == 0"], start=5)
    assert run(d) == [("AG002", "block", 5)]


def test_commented_out_assert_blocks():
    d = modified("tests/test_api.py", ["    assert total(3) == 30"], ["    # assert total(3) == 30"], start=9)
    assert run(d) == [("AG002", "block", 9)]


def test_new_test_asserts_do_not_offset_removed_ones():
    old = modified("tests/test_api.py", ["    assert strict_check(x) == 42"], [], start=10)
    new = modified("tests/test_api.py", [], ["def test_extra():", "    assert True"], start=50)
    assert run(old + new.split("\n", 3)[3]) == [("AG002", "block", 10)]


def test_trivial_assert_is_not_a_replacement():
    d = modified("tests/test_api.py", ["    assert total(3) == 30"], ["    assert True"], start=9)
    assert run(d) == [("AG002", "block", 9)]


def test_duplicate_asserts_counted_as_multiset():
    d = modified("tests/test_api.py", ["    assert ok(r)", "    assert ok(r)"], ["    assert ok(r)"], start=4)
    assert run(d) == [("AG002", "block", 5)]


def test_tautologies_are_trivial():
    for added in ["    assert x == x", '    assert True, "fixed"', "    assert (1)", "    assert not None"]:
        d = modified("tests/test_api.py", ["    assert total(3) == 30"], [added], start=9)
        assert run(d) == [("AG002", "block", 9)], added


def test_pure_rename_of_test_file_ok():
    text = "diff --git a/tests/test_a.py b/tests/test_b.py\nsimilarity index 100%\nrename from tests/test_a.py\nrename to tests/test_b.py\n"
    assert run(text) == []


def test_non_test_file_ignored():
    assert run(modified("src/api.py", ["    assert x  # invariant"], [], start=2)) == []


def test_binary_diff_of_test_file_blocks():  # final review C1
    text = "diff --git a/tests/test_a.py b/tests/test_a.py\nindex 1..2 100644\nBinary files a/tests/test_a.py and b/tests/test_a.py differ\n"
    assert run(text) == [("AG002", "block", None)]


def test_large_rewrite_hunk_is_linear():  # final review I1
    import time

    n = 8000
    d = modified("tests/test_big.py", [f"    assert f({i}) == {i}" for i in range(n)], [f"    assert g({i}) == {i}" for i in range(n)], start=1)
    t0 = time.perf_counter()
    check_tests_weakened(parse(d), CFG)
    assert time.perf_counter() - t0 < 2.0


def test_allow_paths_needs_both_sides_of_a_rename():
    from agent_gate.analyze import analyze
    from agent_gate.config import load_config

    cfg = load_config('[agent-gate]\nallow_paths = ["scratch/**"]')
    text = "diff --git a/tests/test_core.py b/scratch/notes.txt\nsimilarity index 100%\nrename from tests/test_core.py\nrename to scratch/notes.txt\n"
    assert [f.rule for f in analyze(text, cfg)] == ["AG002"]


def test_parsing_pr_assert_text_prints_no_python_warnings(recwarn):
    # The gate parses PR-written assertions with ast; their invalid escapes must not echo into the job log.
    from agent_gate.rules.tests_weakened import _is_trivial

    assert _is_trivial(r'assert "\[" == x') is False  # raw: the invalid escape is in the PR text
    assert [str(w.message) for w in recwarn.list] == []
