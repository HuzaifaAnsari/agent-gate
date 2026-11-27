import pytest
import time

from agent_gate.diff import parse

MODIFY = """\
diff --git a/src/calc.py b/src/calc.py
index 111..222 100644
--- a/src/calc.py
+++ b/src/calc.py
@@ -1,3 +1,3 @@
 def add(a, b):
-    return a - b
+    return a + b

"""

ADD = """\
diff --git a/tests/test_new.py b/tests/test_new.py
new file mode 100644
index 000..333
--- /dev/null
+++ b/tests/test_new.py
@@ -0,0 +1,2 @@
+def test_x():
+    assert 1
"""

DELETE = """\
diff --git a/tests/test_old.py b/tests/test_old.py
deleted file mode 100644
index 444..000
--- a/tests/test_old.py
+++ /dev/null
@@ -1,2 +0,0 @@
-def test_y():
-    assert 2
"""

RENAME = """\
diff --git a/tests/test_a.py b/tests/test_b.py
similarity index 100%
rename from tests/test_a.py
rename to tests/test_b.py
"""

BINARY = """\
diff --git a/img.png b/img.png
index 555..666 100644
Binary files a/img.png and b/img.png differ
"""


def test_parse_added_modified_deleted():
    files = parse(MODIFY + ADD + DELETE)
    assert [(f.path, f.status) for f in files] == [
        ("src/calc.py", "M"),
        ("tests/test_new.py", "A"),
        ("tests/test_old.py", "D"),
    ]
    mod = files[0]
    assert mod.removed == ((2, "    return a - b"),)
    assert mod.added == ((2, "    return a + b"),)
    assert len(mod.hunks) == 1
    assert files[2].removed[0] == (1, "def test_y():")


def test_parse_rename_without_content():
    (f,) = parse(RENAME)
    assert f.status == "R"
    assert f.path == "tests/test_b.py"
    assert f.old_path == "tests/test_a.py"
    assert f.added == () and f.removed == ()


def test_parse_binary():
    (f,) = parse(BINARY)
    assert f.is_binary is True
    assert f.path == "img.png"


def test_parse_crlf():
    files = parse(MODIFY.replace("\n", "\r\n"))
    assert files[0].added == ((2, "    return a + b"),)
    assert all("\r" not in t for _, t in files[0].added + files[0].removed)


def test_parse_new_file_line_numbers():
    (f,) = parse(ADD)
    assert f.added[0] == (1, "def test_x():")
    assert f.old_path is None


def test_parse_no_newline_marker_ignored():
    text = MODIFY.rstrip("\n") + "\n\\ No newline at end of file\n"
    (f,) = parse(text)
    assert f.added == ((2, "    return a + b"),)


def test_parse_content_that_looks_like_file_header():
    text = (
        "diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n"
        "@@ -1,2 +1,2 @@\n--- old comment\n+++ new comment\n select 1;\n"
    )
    (f,) = parse(text)
    assert f.removed == ((1, "-- old comment"),)
    assert f.added == ((1, "++ new comment"),)


def test_parse_c_quoted_path_not_skipped():
    text = (
        'diff --git "a/tests/t\\303\\251st_x.py" "b/tests/t\\303\\251st_x.py"\n'
        "deleted file mode 100644\n"
        '--- "a/tests/t\\303\\251st_x.py"\n+++ /dev/null\n'
        "@@ -1 +0,0 @@\n-def test_x(): assert 1\n"
    )
    (f,) = parse(text)
    assert f.path == "tests/tést_x.py"
    assert f.status == "D"


def test_parse_path_containing_b_slash_uses_plus_line():
    text = (
        "diff --git a/x b/tests/test_y.py b/x b/tests/test_y.py\n"
        "--- a/x b/tests/test_y.py\n+++ b/x b/tests/test_y.py\n"
        "@@ -1 +1 @@\n-assert 1\n+assert 2\n"
    )
    (f,) = parse(text)
    assert f.path == "x b/tests/test_y.py"


def test_parse_binary_with_space_in_name_splits_header_in_middle():
    (f,) = parse('diff --git a/my img.png b/my img.png\nBinary files a/my img.png and b/my img.png differ\n')
    assert f.path == "my img.png"


def test_parse_unparseable_header_fails_closed():
    with pytest.raises(ValueError, match="cannot parse"):
        parse("diff --git garbage\n@@ -1 +1 @@\n-a\n+b\n")


def test_parse_empty_diff():
    assert parse("") == []


def test_parse_large_diff_under_2s():
    n = 200_000
    body = "".join(f"+x = {i}\n" for i in range(n))
    text = f"diff --git a/big.py b/big.py\nnew file mode 100644\n--- /dev/null\n+++ b/big.py\n@@ -0,0 +1,{n} @@\n{body}"
    t0 = time.perf_counter()
    (f,) = parse(text)
    assert len(f.added) == n
    assert time.perf_counter() - t0 < 2.0
