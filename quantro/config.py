"""
Quantro 2.0 Configuration & Permissions System
Manages provider credentials, model registry, granular permission policies, MCP servers, and system paths.
"""

import copy
import os
import re
import json
from pathlib import Path
from typing import Dict, Any, Optional, List

CONFIG_DIR = Path.home() / ".quantro"
CONFIG_FILE = CONFIG_DIR / "config.json"
SESSIONS_DIR = CONFIG_DIR / "sessions"
SKILLS_GLOBAL_DIR = CONFIG_DIR / "skills"

DEFAULT_PROVIDERS = {
    "free": {
        "name": "Quantro Free (Keyless)",
        "base_url": "https://text.pollinations.ai/openai",
        "env_var": "POLLINATIONS_API_KEY",
        "requires_api_key": False,
        "is_free_tier": True,
        "default_model": "openai-fast",
        "free_models": [
            "openai-fast",
            "openai"
        ],
        "recommended_models": [
            "openai-fast",
            "openai"
        ]
    },
    "ollama": {
        "name": "Ollama Local (Keyless)",
        "base_url": "http://localhost:11434/v1",
        "env_var": "OLLAMA_API_KEY",
        "requires_api_key": False,
        "is_free_tier": True,
        "default_model": "qwen2.5-coder:7b",
        "free_models": [
            "qwen2.5-coder:7b",
            "deepseek-r1:8b",
            "llama3.1:8b"
        ],
        "recommended_models": [
            "qwen2.5-coder:7b",
            "deepseek-r1:8b",
            "llama3.1:8b"
        ]
    },
    "openrouter": {
        "name": "OpenRouter (Free + Paid)",
        "base_url": "https://openrouter.ai/api/v1",
        "env_var": "OPENROUTER_API_KEY",
        "requires_api_key": True,
        "is_free_tier": True,
        "default_model": "openrouter/free",
        "free_models": [
            "openrouter/free",
            "google/gemma-4-31b-it:free",
            "google/gemma-4-26b-a4b-it:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "nvidia/nemotron-3.5-lightning:free",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "recursive/flint-v1.0:free"
        ],
        "recommended_models": [
            "openrouter/free",
            "google/gemma-4-31b-it:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "nvidia/nemotron-3.5-lightning:free",
            "deepseek/deepseek-chat",
            "anthropic/claude-3.5-sonnet",
            "openai/gpt-4o",
            "google/gemini-2.5-pro"
        ]
    },
    "opencode": {
        "name": "OpenCode Zen (Free + Paid)",
        "base_url": "https://opencode.ai/zen/v1",
        "env_var": "OPENCODE_API_KEY",
        "requires_api_key": True,
        "is_free_tier": True,
        "default_model": "big-pickle",
        "free_models": [
            "big-pickle",
            "deepseek-v4.1-flash-free",
            "mimo-v2.6-flash-free",
            "nemotron-3.5-lightning-free",
            "flint-40b-free"
        ],
        "recommended_models": [
            "big-pickle",
            "deepseek-v4.1-flash-free",
            "mimo-v2.6-flash-free",
            "nemotron-3.5-lightning-free",
            "flint-40b-free"
        ]
    },
    "groq": {
        "name": "Groq (Free Tier)",
        "base_url": "https://api.groq.com/openai/v1",
        "env_var": "GROQ_API_KEY",
        "requires_api_key": True,
        "is_free_tier": True,
        "default_model": "llama-3.3-70b-versatile",
        "free_models": [
            "llama-3.3-70b-versatile",
            "qwen/qwen3-32b",
            "moonshotai/kimi-k2-instruct"
        ],
        "recommended_models": [
            "llama-3.3-70b-versatile",
            "qwen/qwen3-32b",
            "moonshotai/kimi-k2-instruct"
        ]
    },
    "github": {
        "name": "GitHub Models (Free Tier)",
        "base_url": "https://models.inference.ai.azure.com",
        "env_var": "GITHUB_TOKEN",
        "requires_api_key": True,
        "is_free_tier": True,
        "default_model": "gpt-4o-mini",
        "free_models": [
            "gpt-4o-mini",
            "gpt-4o",
            "DeepSeek-R1",
            "Meta-Llama-3.3-70B-Instruct"
        ],
        "recommended_models": [
            "gpt-4o-mini",
            "gpt-4o",
            "DeepSeek-R1",
            "Meta-Llama-3.3-70B-Instruct"
        ]
    },
    "gemini": {
        "name": "Google Gemini (Free Tier)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "env_var": "GEMINI_API_KEY",
        "requires_api_key": True,
        "is_free_tier": True,
        "default_model": "gemini-2.5-flash",
        "free_models": [
            "gemini-2.5-flash",
            "gemini-2.5-pro"
        ],
        "recommended_models": [
            "gemini-2.5-flash",
            "gemini-2.5-pro",
            "gemini-1.5-pro",
            "gemini-1.5-flash"
        ]
    },
    "deepseek": {
        "name": "DeepSeek Official",
        "base_url": "https://api.deepseek.com/v1",
        "env_var": "DEEPSEEK_API_KEY",
        "requires_api_key": True,
        "is_free_tier": False,
        "default_model": "deepseek-chat",
        "free_models": [],
        "recommended_models": [
            "deepseek-chat",
            "deepseek-reasoner"
        ]
    },
    "openai": {
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "env_var": "OPENAI_API_KEY",
        "requires_api_key": True,
        "is_free_tier": False,
        "default_model": "gpt-4o",
        "free_models": [],
        "recommended_models": [
            "gpt-4o",
            "gpt-4o-mini",
            "o3-mini",
            "o1"
        ]
    }
}

SAFE_READ_COMMANDS = {
    "git status", "git diff", "git log", "git branch", "git show",
    "ls", "dir", "pwd", "cat", "head", "tail", "grep", "which",
    "pytest", "python -m unittest", "cargo test", "cargo check",
    "npm test", "bun test", "ruff check", "flake8", "mypy"
}

STRICT_DANGEROUS_TOKENS = {
    "rm", "rmdir", "sudo", "su", "chmod", "chown", "dd", "mkfs",
    "kill", "pkill", "killall", "shutdown", "reboot", "poweroff"
}

STRICT_DANGEROUS_PHRASES = (
    "git push",
    "git reset --hard",
    "git clean",
)

STRICT_DANGEROUS_COMMANDS = STRICT_DANGEROUS_TOKENS | set(STRICT_DANGEROUS_PHRASES)

SHELL_META_RE = re.compile(r"[;&|`><\r\n]|\$\(")

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": "2.0.0",
    "active_provider": "free",
    "active_model": "openai-fast",
    "active_agent": "build",
    "permissions": {
        "bash": "ask",          # "ask" | "allow" | "deny"
        "safe_whitelist_auto": True,
        "strict_dangerous_ask": True,
        "file_write": "allow",
        "file_edit": "allow",
        "file_read": "allow",
        "web_access": "allow"
    },
    "auto_compact": {
        "enabled": True,
        "threshold_tokens": 35000,
        "prune_tool_outputs": True
    },
    "mcp_servers": {},
    "providers": {
        "free": {"api_key": ""},
        "ollama": {"api_key": ""},
        "openrouter": {"api_key": ""},
        "opencode": {"api_key": ""},
        "groq": {"api_key": ""},
        "github": {"api_key": ""},
        "gemini": {"api_key": ""},
        "deepseek": {"api_key": ""},
        "openai": {"api_key": ""}
    },
    "max_tokens": 4096,
    "temperature": 0.2
}


class ConfigManager:
    """Handles ~/.quantro/config.json with granular security policies, MCP, and env fallbacks."""

    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = config_path or CONFIG_FILE
        self.config: Dict[str, Any] = self._load()
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        SKILLS_GLOBAL_DIR.mkdir(parents=True, exist_ok=True)

    def _load(self) -> Dict[str, Any]:
        """Loads configuration from disk or initializes defaults."""
        if not self.config_path.exists():
            data = copy.deepcopy(DEFAULT_CONFIG)
            self._save_raw(data)
            return data

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                merged = copy.deepcopy(DEFAULT_CONFIG)
                if isinstance(loaded, dict):
                    for key, val in loaded.items():
                        if isinstance(val, dict) and key in merged and isinstance(merged[key], dict):
                            merged[key].update(val)
                        else:
                            merged[key] = val
                return merged
        except Exception:
            return copy.deepcopy(DEFAULT_CONFIG)

    def _save_raw(self, data: Dict[str, Any]) -> None:
        """Writes configuration dictionary atomically to disk with private permissions."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.config_path.with_suffix(".json.tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.config_path)
        if os.name == "posix":
            try:
                os.chmod(self.config_path, 0o600)
            except OSError:
                pass

    def save(self) -> None:
        """Persists in-memory config to disk."""
        self._save_raw(self.config)

    @property
    def active_provider(self) -> str:
        return self.config.get("active_provider", "free")

    @active_provider.setter
    def active_provider(self, provider: str) -> None:
        if provider in DEFAULT_PROVIDERS:
            self.config["active_provider"] = provider
            self.save()

    @property
    def active_model(self) -> str:
        return self.config.get("active_model", "openai-fast")

    @active_model.setter
    def active_model(self, model: str) -> None:
        self.config["active_model"] = model
        self.save()

    def requires_api_key(self, provider: Optional[str] = None) -> bool:
        """Returns False for keyless providers such as 'free' (Pollinations) and local 'ollama'."""
        prov = provider or self.active_provider
        return bool(DEFAULT_PROVIDERS.get(prov, {}).get("requires_api_key", True))

    def is_free_model(self, model: str, provider: Optional[str] = None) -> bool:
        """Returns True if the model/provider combination is zero-cost."""
        if provider in ("free", "ollama"):
            return True
        m_low = (model or "").lower()
        if (
            m_low.endswith(":free")
            or m_low.endswith("-free")
            or m_low in ("openrouter/free", "big-pickle", "openai-fast")
        ):
            return True
        if provider is not None:
            return model in DEFAULT_PROVIDERS.get(provider, {}).get("free_models", [])
        return False

    def resolve_model_spec(self, spec: str) -> tuple[str, str]:
        """
        Parses 'provider:model' (e.g. 'free:openai-fast', 'ollama:qwen2.5-coder:7b')
        or bare model names into (provider, model_id).
        """
        raw = spec.strip()
        # Explicit 'provider:model' prefix (only when left side is a known provider)
        if ":" in raw:
            prefix, rest = raw.split(":", 1)
            if prefix in DEFAULT_PROVIDERS and rest:
                return prefix, rest

        # Known provider default shortcut when user passes a provider name like 'free'
        if raw in DEFAULT_PROVIDERS:
            return raw, DEFAULT_PROVIDERS[raw]["default_model"]

        # Direct match against provider catalogs
        for p_id, info in DEFAULT_PROVIDERS.items():
            if raw in info.get("free_models", []) or raw in info.get("recommended_models", []):
                return p_id, raw

        # Heuristic fallback
        if raw.endswith(":free") or raw == "openrouter/free":
            return "openrouter", raw
        if raw.endswith("-free") or raw == "big-pickle":
            return "opencode", raw
        if "/" in raw:
            return "openrouter", raw
        if raw.startswith("gemini"):
            return "gemini", raw
        if raw.startswith("deepseek"):
            return "deepseek", raw
        if raw.startswith(("gpt-", "o1", "o3")):
            return "openai", raw
        return self.active_provider, raw

    @property
    def active_agent(self) -> str:
        return self.config.get("active_agent", "build")

    @active_agent.setter
    def active_agent(self, agent: str) -> None:
        self.config["active_agent"] = agent
        self.save()

    @property
    def bash_permission(self) -> str:
        return self.config.get("permissions", {}).get("bash", "ask")

    @bash_permission.setter
    def bash_permission(self, policy: str) -> None:
        if "permissions" not in self.config:
            self.config["permissions"] = {}
        self.config["permissions"]["bash"] = policy
        self.save()

    @property
    def auto_compact_enabled(self) -> bool:
        return self.config.get("auto_compact", {}).get("enabled", True)

    @property
    def auto_compact_threshold(self) -> int:
        return self.config.get("auto_compact", {}).get("threshold_tokens", 35000)

    @property
    def mcp_servers(self) -> Dict[str, Any]:
        return self.config.get("mcp_servers", {})

    def is_safe_command(self, cmd: str) -> bool:
        """Checks if command matches safe read-only patterns without shell chaining or redirection."""
        if not self.config.get("permissions", {}).get("safe_whitelist_auto", True):
            return False
        cmd_clean = cmd.strip()
        if not cmd_clean or SHELL_META_RE.search(cmd_clean):
            return False
        if self.is_strictly_dangerous(cmd_clean):
            return False
        for safe in SAFE_READ_COMMANDS:
            if cmd_clean == safe or cmd_clean.startswith(safe + " "):
                return True
        return False

    def is_strictly_dangerous(self, cmd: str) -> bool:
        """Checks if command contains dangerous mutating primitives across chained segments."""
        cmd_clean = cmd.strip()
        if not cmd_clean:
            return False
        segments = re.split(r"(?:&&|\|\||[;|\r\n])+", cmd_clean)
        all_tokens: List[str] = []
        for seg in segments:
            norm = " ".join(seg.strip().split())
            if not norm:
                continue
            for phrase in STRICT_DANGEROUS_PHRASES:
                if norm == phrase or norm.startswith(phrase + " ") or f" {phrase}" in norm:
                    return True
            seg_tokens = [tok.lstrip("$(").rstrip(")") for tok in norm.split()]
            all_tokens.extend(seg_tokens)
            for tok in seg_tokens:
                if tok in STRICT_DANGEROUS_TOKENS:
                    return True
        if ("curl" in all_tokens or "wget" in all_tokens) and ("bash" in all_tokens or "sh" in all_tokens):
            return True
        return False

    def get_api_key(self, provider: Optional[str] = None) -> Optional[str]:
        """Resolves API key with priority: env var > config file."""
        prov = provider or self.active_provider
        prov_info = DEFAULT_PROVIDERS.get(prov, {})
        env_var = prov_info.get("env_var", "")

        if env_var and os.getenv(env_var):
            return os.getenv(env_var)

        providers_dict = self.config.get("providers", {})
        prov_cfg = providers_dict.get(prov, {})
        key = prov_cfg.get("api_key", "").strip()
        if key:
            return key

        return None

    def set_api_key(self, provider: str, key: str) -> None:
        """Stores API key for a provider."""
        if "providers" not in self.config:
            self.config["providers"] = {}
        if provider not in self.config["providers"]:
            self.config["providers"][provider] = {}
        self.config["providers"][provider]["api_key"] = key.strip()
        self.save()

    def get_base_url(self, provider: Optional[str] = None) -> str:
        prov = provider or self.active_provider
        prov_info = DEFAULT_PROVIDERS.get(prov, {})
        return prov_info.get("base_url", "https://openrouter.ai/api/v1")

    def get_recommended_models(self, provider: Optional[str] = None) -> List[str]:
        prov = provider or self.active_provider
        return DEFAULT_PROVIDERS.get(prov, {}).get("recommended_models", [])


config_manager = ConfigManager()
