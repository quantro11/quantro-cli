"""Tests for Quantro Free Models ecosystem, keyless execution, live discovery, and zero-cost accounting."""

import subprocess
import sys
from pathlib import Path
import httpx

from quantro.agent.loop import AgentEngine
from quantro.agent.memory import MemoryManager
from quantro.cli import handle_slash_command, parse_cli_args
from quantro.config import ConfigManager, config_manager
from quantro.models import discover_free_models, get_builtin_free_models
from quantro.session.storage import Session, SessionStore


def test_default_provider_is_keyless_free(tmp_path: Path):
    cfg = ConfigManager(config_path=tmp_path / "cfg.json")
    assert cfg.active_provider == "free"
    assert cfg.active_model == "openai-fast"
    assert cfg.requires_api_key("free") is False
    assert cfg.requires_api_key("ollama") is False
    assert cfg.requires_api_key("openrouter") is True
    assert cfg.is_free_model("openai-fast", "free") is True
    assert cfg.is_free_model("google/gemma-4-31b-it:free", "openrouter") is True
    assert cfg.is_free_model("big-pickle", "opencode") is True
    assert cfg.is_free_model("gpt-4o", "openai") is False


def test_resolve_model_spec_handles_prefixes_and_aliases(tmp_path: Path):
    cfg = ConfigManager(config_path=tmp_path / "cfg.json")
    assert cfg.resolve_model_spec("free:openai-fast") == ("free", "openai-fast")
    assert cfg.resolve_model_spec("ollama:qwen2.5-coder:7b") == ("ollama", "qwen2.5-coder:7b")
    assert cfg.resolve_model_spec("free") == ("free", "openai-fast")
    assert cfg.resolve_model_spec("google/gemma-4-31b-it:free") == ("openrouter", "google/gemma-4-31b-it:free")
    assert cfg.resolve_model_spec("deepseek-v4.1-flash-free") == ("opencode", "deepseek-v4.1-flash-free")
    assert cfg.resolve_model_spec("llama-3.3-70b-versatile") == ("groq", "llama-3.3-70b-versatile")


def test_free_models_have_zero_cost(tmp_path: Path):
    mem = MemoryManager(tmp_path)
    assert mem.calculate_cost("openai-fast", 100_000, 50_000, provider="free") == 0.0
    assert mem.calculate_cost("qwen2.5-coder:7b", 100_000, 50_000, provider="ollama") == 0.0
    assert mem.calculate_cost("google/gemma-4-31b-it:free", 100_000, 50_000, provider="openrouter") == 0.0
    assert mem.calculate_cost("big-pickle", 100_000, 50_000, provider="opencode") == 0.0


def test_agent_engine_runs_keyless_free_provider_without_api_key(tmp_path: Path, monkeypatch):
    store = SessionStore(storage_dir=tmp_path / "sessions")
    monkeypatch.setattr("quantro.agent.loop.session_store", store)
    monkeypatch.setitem(config_manager.config, "active_provider", "free")
    monkeypatch.setitem(config_manager.config, "active_model", "openai-fast")
    monkeypatch.setattr(config_manager, "get_api_key", lambda provider=None: None)

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["has_auth"] = "authorization" in {k.lower() for k in request.headers.keys()}
        body = (
            'data: {"choices":[{"delta":{"content":"Merhaba ücretsiz modelden!"}}]}\n\n'
            'data: {"usage":{"prompt_tokens":40,"completion_tokens":10},"choices":[]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode("utf-8"))

    sess = Session(session_id="free-e2e", project_dir=str(tmp_path), model="openai-fast", provider="free")
    out = AgentEngine(sess, auto_approve=True, transport=httpx.MockTransport(handler)).run("Selam")

    assert out == "Merhaba ücretsiz modelden!"
    assert "text.pollinations.ai/openai/chat/completions" in captured["url"]
    assert captured["has_auth"] is False
    assert sess.total_cost_usd == 0.0


def test_discover_free_models_live_and_offline():
    offline = discover_free_models(live=False)
    assert len(offline) >= len(get_builtin_free_models())
    # Keyless models come first
    assert offline[0]["keyless"] is True

    def mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "text.pollinations.ai/models" in url:
            return httpx.Response(
                200,
                json=[{"name": "openai-fast", "description": "GPT-OSS 20B Free", "tools": True, "reasoning": True}],
            )
        if "openrouter.ai" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "demo/live-model:free", "name": "Live Free", "supported_parameters": ["tools"]},
                        {"id": "paid/model", "name": "Paid"},
                    ]
                },
            )
        if "opencode.ai" in url:
            return httpx.Response(
                200,
                json={"data": [{"id": "live-zen-free", "name": "Zen Live Free", "description": "reasoning"}]},
            )
        if "11434/api/tags" in url:
            return httpx.Response(200, json={"models": [{"name": "codellama:7b"}]})
        return httpx.Response(404)

    live = discover_free_models(live=True, transport=httpx.MockTransport(mock_handler))
    pairs = {(m["provider"], m["model"]) for m in live}
    assert ("free", "openai-fast") in pairs
    assert ("ollama", "codellama:7b") in pairs
    assert ("openrouter", "demo/live-model:free") in pairs
    assert ("openrouter", "paid/model") not in pairs
    assert ("opencode", "live-zen-free") in pairs


def test_cli_free_flags_slash_model_and_models_subcommand(tmp_path: Path, monkeypatch):
    a_free = parse_cli_args(["cli", "--free"])
    assert a_free.subcommand == "cli" and a_free.use_free is True

    a_models_free = parse_cli_args(["models", "--free", "--offline"])
    assert a_models_free.subcommand == "models" and a_models_free.free_only is True and a_models_free.offline is True

    store = SessionStore(storage_dir=tmp_path / "sessions")
    monkeypatch.setattr("quantro.cli.session_store", store)
    monkeypatch.setattr(config_manager, "save", lambda: None)

    old_p = config_manager.config["active_provider"]
    old_m = config_manager.config["active_model"]
    try:
        sess = Session(session_id="m-test", project_dir=str(tmp_path))
        eng = AgentEngine(sess)
        assert handle_slash_command("/model free:openai-fast", sess, eng) is True
        assert config_manager.active_provider == "free"
        assert config_manager.active_model == "openai-fast"
        assert sess.provider == "free" and sess.model == "openai-fast"
    finally:
        config_manager.config["active_provider"] = old_p
        config_manager.config["active_model"] = old_m

    proc = subprocess.run(
        [sys.executable, "-m", "quantro.cli", "models", "--free", "--offline"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0
    assert "free:openai-fast" in proc.stdout
    assert "No API Key" in proc.stdout
