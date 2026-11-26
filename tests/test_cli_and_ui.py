"""Tests for CLI commands, completer, @file mention expansion, git safety, and UI rendering."""

import subprocess
import sys
from pathlib import Path
from prompt_toolkit.document import Document

from quantro import __version__, ui
from quantro.agent.loop import AgentEngine
from quantro.cli import (
    QuantroCompleter,
    expand_file_mentions,
    handle_git_commit,
    handle_git_review,
    handle_slash_command,
    parse_cli_args,
)
from quantro.config import config_manager
from quantro.session.storage import Session, SessionStore


def test_completer_slash_and_at_mentions(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "engine.py").write_text("x = 1\n", encoding="utf-8")
    completer = QuantroCompleter(tmp_path)

    slash_comps = [c.text for c in completer.get_completions(Document("/co"), None)]
    assert "/commit" in slash_comps
    assert "/compact" in slash_comps
    assert "/cost" in slash_comps

    file_comps = [c.text for c in completer.get_completions(Document("check @eng"), None)]
    assert "@src/engine.py" in file_comps


def test_expand_file_mentions_text_binary_and_truncation(tmp_path: Path):
    (tmp_path / "note.txt").write_text("hello quantro", encoding="utf-8")
    (tmp_path / "bin.dat").write_bytes(b"\x00\x01\x02binary")
    (tmp_path / "huge.txt").write_text("A" * 70000, encoding="utf-8")

    expanded = expand_file_mentions("Check @note.txt and @note.txt and @bin.dat and @huge.txt", tmp_path)
    assert expanded.count("[REFERENCED FILE: note.txt]") == 1
    assert "hello quantro" in expanded
    assert "bin.dat" not in expanded or "[REFERENCED FILE: bin.dat]" not in expanded
    assert "truncated at 64 KB" in expanded


def test_slash_commands_undo_init_agent_and_exit(tmp_path: Path, monkeypatch):
    store = SessionStore(storage_dir=tmp_path / "sessions")
    monkeypatch.setattr("quantro.cli.session_store", store)
    monkeypatch.setattr(config_manager, "save", lambda: None)

    sess = Session(session_id="slash-1", project_dir=str(tmp_path))
    engine = AgentEngine(sess, auto_approve=True)

    # /init creates QUANTRO.md
    assert handle_slash_command("/init", sess, engine) is True
    assert (tmp_path / "QUANTRO.md").exists()

    # /agent switches to omni
    old_agent = config_manager.config["active_agent"]
    try:
        assert handle_slash_command("/agent omni", sess, engine) is True
        assert config_manager.active_agent == "omni"
    finally:
        config_manager.config["active_agent"] = old_agent

    # /undo removes newly created file
    engine.executor.fs.write_file("temp_undo.py", "a = 1\n")
    assert (tmp_path / "temp_undo.py").exists()
    assert handle_slash_command("/undo", sess, engine) is True
    assert not (tmp_path / "temp_undo.py").exists()

    # /exit returns False
    assert handle_slash_command("/exit", sess, engine) is False


def test_handle_git_commit_avoids_shell_injection(tmp_path: Path, monkeypatch):
    # Initialize real temporary git repo
    subprocess.run(["git", "init"], cwd=str(tmp_path), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@quantro.local"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.name", "Quantro Test"], cwd=str(tmp_path), check=True)
    (tmp_path / "a.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(tmp_path), check=True, capture_output=True)

    # Make a change
    (tmp_path / "a.txt").write_text("v2\n", encoding="utf-8")
    sess = Session(session_id="git-safe", project_dir=str(tmp_path))
    engine = AgentEngine(sess, auto_approve=True)

    pwn_marker = tmp_path / "pwned"
    malicious_msg = f"fix: safe $(touch {pwn_marker})"
    monkeypatch.setattr(engine, "run", lambda _prompt, max_steps=1: malicious_msg)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "e")

    handle_git_commit(engine, sess)

    assert not pwn_marker.exists(), "Shell injection occurred in /commit!"
    log_out = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=str(tmp_path), capture_output=True, text=True)
    assert log_out.stdout.strip() == malicious_msg


def test_handle_git_review_restores_role_on_exception(tmp_path: Path, monkeypatch):
    sess = Session(session_id="rev-safe", project_dir=str(tmp_path))
    engine = AgentEngine(sess, auto_approve=True, role="build")
    monkeypatch.setattr(
        engine.executor.shell,
        "run_bash",
        lambda _cmd, auto_approve=True: {"success": True, "output": "diff --git a/x b/x\n+line"},
    )

    def boom(_prompt, max_steps=5):
        assert engine.role == "review"
        raise RuntimeError("simulated error")

    monkeypatch.setattr(engine, "run", boom)
    try:
        handle_git_review(engine, sess)
    except RuntimeError:
        pass
    assert engine.role == "build"


def test_parse_cli_args_supports_cli_alias_and_direct_prompts():
    a_empty = parse_cli_args([])
    assert a_empty.subcommand is None and a_empty.prompt is None

    a_cli = parse_cli_args(["cli"])
    assert a_cli.subcommand == "cli" and a_cli.prompt is None

    a_cli_flags = parse_cli_args(["cli", "-a", "omni", "-y"])
    assert a_cli_flags.subcommand == "cli" and a_cli_flags.agent == "omni" and a_cli_flags.auto is True

    a_root_before_cli = parse_cli_args(["-a", "review", "cli"])
    assert a_root_before_cli.subcommand == "cli" and a_root_before_cli.agent == "review"

    a_direct = parse_cli_args(["-c", "fix", "login", "bug"])
    assert a_direct.subcommand is None and a_direct.cont is True and a_direct.prompt == "fix login bug"

    a_run = parse_cli_args(["run", "hello", "world", "-y"])
    assert a_run.subcommand == "run" and a_run.prompt == "hello world" and a_run.auto is True


def test_cli_subprocess_smoke_commands():
    for args, expected in [
        (["--version"], f"quantro {__version__}"),
        (["models"], "OpenRouter"),
        (["stats"], "Total Stored Sessions"),
        (["session", "list"], "Sessions"),
    ]:
        proc = subprocess.run(
            [sys.executable, "-m", "quantro.cli", *args],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert proc.returncode == 0, f"{args} failed: {proc.stderr}"
        assert expected in proc.stdout


def test_ui_render_helpers_smoke(tmp_path: Path):
    ui.render_system_launch("id1", "gpt-4o", "openai", str(tmp_path), role="omni", tool_count=15)
    ui.render_user_message("hello")
    ui.render_assistant_card("done", "gpt-4o")
    ui.render_diff("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n", filename="x.py", additions=1, deletions=1)
    ui.render_help()
