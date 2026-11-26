"""Tests for AgentEngine SSE loop, SubAgentRunner role isolation, MemoryManager, and SkillManager."""

import json
from pathlib import Path
import httpx
import pytest

from quantro.agent.loop import AgentEngine
from quantro.agent.memory import MemoryManager
from quantro.agent.roles import ROLE_DEFINITIONS
from quantro.agent.subagent import SubAgentRunner
from quantro.config import config_manager
from quantro.session.storage import Session, SessionStore
from quantro.skills import SkillManager


def _sse_response(events) -> httpx.Response:
    body = "".join(f"data: {json.dumps(ev)}\n\n" for ev in events) + "data: [DONE]\n\n"
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode("utf-8"))


def test_roles_and_memory_manager(tmp_path: Path):
    assert {"build", "plan", "review", "test", "omni"}.issubset(ROLE_DEFINITIONS.keys())

    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    mem = MemoryManager(tmp_path)

    assert mem.calculate_cost("gpt-4o", 1_000_000, 1_000_000) == pytest.approx(12.50)
    assert mem.calculate_cost("unknown-model", 1_000_000, 0) == pytest.approx(1.00)

    created = mem.initialize_project_memory()
    assert Path(created).exists()
    sys_prompt = mem.build_system_prompt("omni")
    assert "OMNI mode" in sys_prompt
    assert "REPOSITORY MEMORY: QUANTRO.md" in sys_prompt
    assert "Python" in sys_prompt

    # Pruning & compaction
    msgs = [
        {"role": "user", "content": "start"},
        {"role": "tool", "content": "A" * 500},
        {"role": "assistant", "content": "step 1"},
        {"role": "user", "content": "next"},
        {"role": "assistant", "content": "step 2"},
        {"role": "user", "content": "recent 1"},
        {"role": "assistant", "content": "recent 2"},
    ]
    pruned_n = mem.prune_tool_outputs(msgs)
    assert pruned_n == 1
    assert "Output pruned" in msgs[1]["content"]

    compacted, dropped = mem.compact_messages(msgs)
    assert dropped > 0
    assert compacted[0]["role"] == "system"
    assert "AUTO-COMPACTED SUMMARY" in compacted[0]["content"]


def test_skill_manager_discovery(tmp_path: Path):
    local_skills = tmp_path / ".quantro" / "skills"
    (local_skills / "custom-dir").mkdir(parents=True)
    (local_skills / "custom-dir" / "SKILL.md").write_text("# Deploy Helper\nSteps here.\n", encoding="utf-8")
    (local_skills / "quick.md").write_text("# Quick Lint\nRun ruff.\n", encoding="utf-8")

    sm = SkillManager(tmp_path)
    sm.global_dir = tmp_path / "empty_global"
    discovered = sm.discover()
    names = {s.name: s.description for s in discovered}
    assert names["custom-dir"] == "Deploy Helper"
    assert names["quick"] == "Quick Lint"


def test_agent_engine_sse_streaming_and_tool_execution(tmp_path: Path, monkeypatch):
    store = SessionStore(storage_dir=tmp_path / "sessions")
    monkeypatch.setattr("quantro.agent.loop.session_store", store)
    monkeypatch.setattr(config_manager, "get_api_key", lambda provider=None: "sk-mock-key")

    call_count = {"n": 0}
    captured_headers = {}

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        captured_headers.update(dict(request.headers))
        if call_count["n"] == 1:
            return _sse_response(
                [
                    {"choices": [{"delta": {"reasoning_content": "Creating file..."}}]},
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_1",
                                            "function": {"name": "write_file", "arguments": '{"path": "hello.py", '},
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "function": {"arguments": '"content": "print(42)\\n"}'},
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                    {"usage": {"prompt_tokens": 120, "completion_tokens": 30}, "choices": []},
                ]
            )
        return _sse_response(
            [
                {"choices": [{"delta": {"content": "Created "}}]},
                {"choices": [{"delta": {"content": "hello.py!"}}]},
                {"usage": {"prompt_tokens": 180, "completion_tokens": 12}, "choices": []},
            ]
        )

    sess = Session(session_id="e2e-sse", project_dir=str(tmp_path))
    engine = AgentEngine(sess, auto_approve=True, transport=httpx.MockTransport(handler))
    answer = engine.run("Create hello.py")

    assert answer == "Created hello.py!"
    assert (tmp_path / "hello.py").read_text(encoding="utf-8") == "print(42)\n"
    assert sess.total_tokens == 342
    assert call_count["n"] == 2
    if "http-referer" in captured_headers:
        assert "quantro11/quantro-cli" in captured_headers["http-referer"]


def test_agent_engine_handles_missing_key_http_and_network_errors(tmp_path: Path, monkeypatch):
    store = SessionStore(storage_dir=tmp_path / "sessions")
    monkeypatch.setattr("quantro.agent.loop.session_store", store)
    monkeypatch.setitem(config_manager.config, "active_provider", "openrouter")
    monkeypatch.setitem(config_manager.config, "active_model", "deepseek/deepseek-chat")

    # Missing API key on a key-requiring provider
    monkeypatch.setattr(config_manager, "get_api_key", lambda provider=None: None)
    sess = Session(session_id="err-test", project_dir=str(tmp_path))
    res_no_key = AgentEngine(sess).run("hi")
    assert "API anahtarı bulunamadı" in res_no_key
    assert "quantro --free" in res_no_key

    # HTTP 500
    monkeypatch.setattr(config_manager, "get_api_key", lambda provider=None: "sk-mock")
    t500 = httpx.MockTransport(lambda _req: httpx.Response(500, text="server fail"))
    res_500 = AgentEngine(sess, transport=t500).run("hi")
    assert "500" in res_500

    # Network exception
    def raise_connect(_req):
        raise httpx.ConnectError("network unreachable")

    res_net = AgentEngine(sess, transport=httpx.MockTransport(raise_connect)).run("hi")
    assert "bağlantı hatası" in res_net


def test_subagent_uses_assigned_role_without_mutating_global_config(tmp_path: Path, monkeypatch):
    store = SessionStore(storage_dir=tmp_path / "sessions")
    monkeypatch.setattr("quantro.agent.loop.session_store", store)
    monkeypatch.setattr(config_manager, "get_api_key", lambda provider=None: "sk-mock")
    original_role = config_manager.active_agent

    seen_system_prompts = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        seen_system_prompts.append(payload["messages"][0]["content"])
        return _sse_response([{"choices": [{"delta": {"content": "Review summary OK"}}]}])

    runner = SubAgentRunner(str(tmp_path), transport=httpx.MockTransport(handler))
    out = runner.dispatch(role="review", prompt="Audit auth.py", max_steps=2)

    assert out["success"] is True
    assert out["role"] == "review"
    assert out["synthesis"] == "Review summary OK"
    assert any("REVIEW mode" in sp for sp in seen_system_prompts)
    assert config_manager.active_agent == original_role
