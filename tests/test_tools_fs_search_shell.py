"""Tests for FileSystemTools, SearchTools, ShellTools, and BackgroundJobManager."""

import sys
import time
from pathlib import Path

from quantro.session.storage import Session
from quantro.tools.fs import FileSystemTools, fuzzy_find_block, run_syntax_diagnostics
from quantro.tools.search import SearchTools
from quantro.tools.shell import ShellTools


def test_syntax_diagnostics_python_and_json(tmp_path: Path):
    assert run_syntax_diagnostics(tmp_path / "ok.py", "x = 1 + 2\n") is None
    err_py = run_syntax_diagnostics(tmp_path / "bad.py", "def broken(:\n    pass\n")
    assert err_py is not None and "SyntaxError" in err_py

    assert run_syntax_diagnostics(tmp_path / "ok.json", '{"a": 1}') is None
    err_json = run_syntax_diagnostics(tmp_path / "bad.json", '{"a": }')
    assert err_json is not None and "JSON SyntaxError" in err_json


def test_fuzzy_find_block_handles_empty_crlf_and_indentation():
    assert fuzzy_find_block("hello world", "") is None

    # CRLF offsets must slice original string accurately without corrupting lines
    crlf_src = "alpha\r\nbeta\r\ngamma\r\ndelta\r\n"
    loc = fuzzy_find_block(crlf_src, "beta\ngamma\n")
    assert loc is not None
    assert crlf_src[loc[0] : loc[1]] == "beta\r\ngamma\r\n"

    # Indentation-tolerant line matching
    indented = "def foo():\n    x = 1\n    return x\n"
    loc2 = fuzzy_find_block(indented, "x = 1\nreturn x")
    assert loc2 is not None
    assert "x = 1" in indented[loc2[0] : loc2[1]]
    assert "return x" in indented[loc2[0] : loc2[1]]


def test_fs_read_write_edit_multi_edit_and_undo_stack(tmp_path: Path):
    session = Session(project_dir=str(tmp_path))
    fs = FileSystemTools(tmp_path, session=session)

    # Write Python file with valid syntax
    w = fs.write_file("sample.py", "def add(a, b):\n    return a + b\n")
    assert w["success"] is True
    assert "diagnostics_warning" not in w
    assert len(session.undo_stack) == 1
    assert session.undo_stack[0]["existed"] is False

    # Read slice
    r = fs.read_file("sample.py", start_line=1, end_line=2)
    assert r["success"] is True and r["line_count"] == 2
    assert "def add" in r["content"]

    # Read past EOF
    r_eof = fs.read_file("sample.py", start_line=99)
    assert r_eof["success"] is True and r_eof["lines_shown"] == 0

    # Edit file with fuzzy match
    e = fs.edit_file("sample.py", "return a + b", "    return (a + b) * 2\n")
    assert e["success"] is True
    assert e["additions"] >= 1 and session.last_diff
    assert "(a + b) * 2" in (tmp_path / "sample.py").read_text(encoding="utf-8")

    # Write invalid syntax triggers diagnostics_warning
    bad_w = fs.write_file("broken.py", "if True\n    print(1)\n")
    assert bad_w["success"] is True
    assert "diagnostics_warning" in bad_w

    # multi_edit atomic rollback on failing second block
    (tmp_path / "multi.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    fail_m = fs.multi_edit(
        "multi.py",
        [
            {"search": "a = 1", "replace": "a = 10"},
            {"search": "does_not_exist", "replace": "z = 99"},
        ],
    )
    assert fail_m["success"] is False
    assert (tmp_path / "multi.py").read_text(encoding="utf-8") == "a = 1\nb = 2\nc = 3\n"

    # multi_edit atomic success
    ok_m = fs.multi_edit(
        "multi.py",
        [
            {"search": "a = 1", "replace": "a = 10"},
            {"search": "c = 3", "replace": "c = 30"},
        ],
    )
    assert ok_m["success"] is True and ok_m["edits_applied"] == 2
    assert (tmp_path / "multi.py").read_text(encoding="utf-8") == "a = 10\nb = 2\nc = 30\n"


def test_search_list_files_and_grep(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("TOKEN_KEY = 'abc'\ndef run():\n    return 42\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("TOKEN_KEY = 'ignored'\n", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "x.pyc").write_text("TOKEN_KEY", encoding="utf-8")

    search = SearchTools(tmp_path)
    lf = search.list_files(".", max_depth=3)
    assert lf["success"] is True
    assert "src/app.py" in lf["files"]
    assert all(".git" not in f and "__pycache__" not in f for f in lf["files"])

    g = search.grep_search("TOKEN_KEY", ".")
    assert g["success"] is True
    assert g["matches_found"] == 1
    assert "src/app.py:1:" in g["matches"][0]

    bad_re = search.grep_search("[unclosed", ".")
    assert bad_re["success"] is False


def test_shell_security_timeout_and_background_jobs(tmp_path: Path, monkeypatch):
    shell = ShellTools(tmp_path)

    # Safe command succeeds without prompt
    res_safe = shell.run_bash("pwd")
    assert res_safe["success"] is True
    assert str(tmp_path.resolve()) in res_safe["output"]

    # Chained dangerous command is blocked even when auto_approve=True
    monkeypatch.setattr("builtins.input", lambda _prompt="": "h")
    res_block = shell.run_bash("pwd && rm -rf /tmp/nonexistent_quantro_test", auto_approve=True)
    assert res_block["success"] is False
    assert res_block.get("aborted") is True

    # Silent hanging command times out promptly
    t0 = time.time()
    res_to = shell.run_bash(f'"{sys.executable}" -c "import time; time.sleep(10)"', auto_approve=True, timeout=1)
    elapsed = time.time() - t0
    assert res_to["success"] is False
    assert "zaman aşımına" in res_to["error"]
    assert elapsed < 5.0

    # Background job lifecycle
    bg = shell.run_in_background(
        f'"{sys.executable}" -u -c "import time; print(\'BG_READY\'); time.sleep(15)"',
        auto_approve=True,
    )
    assert bg["success"] is True
    job_id = bg["job_id"]
    try:
        logs = shell.get_background_logs(job_id, lines=10)
        assert logs["success"] is True
        assert "BG_READY" in logs["output"]
        listing = shell.list_background_jobs()
        assert listing["success"] is True
        assert any(j["job_id"] == job_id for j in listing["jobs"])
    finally:
        stop_res = shell.stop_background_job(job_id)
        assert stop_res["success"] is True
