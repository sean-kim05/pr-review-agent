"""Tests for the diff parser (Prompt 3)."""

from core.diff_parser import parse_diff, reconstruct_new_files

SAMPLE_DIFF = """\
diff --git a/calc.py b/calc.py
index 1111111..2222222 100644
--- a/calc.py
+++ b/calc.py
@@ -1,4 +1,5 @@
 def add(a, b):
-    return a + b
+    # add two numbers
+    return a + b + 0

 def sub(a, b):
@@ -10,2 +11,3 @@ def sub(a, b):
 def mul(a, b):
+    print("multiplying")
     return a * b
"""

NEW_FILE_DIFF = """\
diff --git a/new_module.py b/new_module.py
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/new_module.py
@@ -0,0 +1,2 @@
+def greet(name):
+    return f"hi {name}"
"""


def test_parses_file_path():
    diff = parse_diff(SAMPLE_DIFF)
    assert [f.path for f in diff.files] == ["calc.py"]
    assert diff.files[0].is_python


def test_extracts_changed_line_numbers():
    diff = parse_diff(SAMPLE_DIFF)
    changed = diff.changed_lines("calc.py")
    # Added lines on the new side: lines 2 and 3 (the comment + modified return),
    # and the print() inside mul.
    assert 2 in changed
    assert 3 in changed
    assert 12 in changed


def test_new_file_flagged_and_parsed():
    diff = parse_diff(NEW_FILE_DIFF)
    assert diff.files[0].is_new
    assert diff.files[0].changed_lines == {1, 2}


def test_empty_diff_returns_no_files():
    assert parse_diff("") .files == []
    assert parse_diff("   ").files == []


def test_reconstruct_places_lines_at_true_numbers():
    files = reconstruct_new_files(NEW_FILE_DIFF)
    content = files["new_module.py"]
    lines = content.split("\n")
    assert lines[0] == "def greet(name):"
    assert lines[1] == '    return f"hi {name}"'
