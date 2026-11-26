"""
Quantro Free & Live Model Discovery Engine
Discovers zero-cost models from keyless public endpoints (Pollinations, local Ollama)
and free-tier providers (OpenRouter :free, OpenCode Zen, Groq, GitHub Models).
"""

from typing import Dict, Any, List, Optional
import httpx

from quantro.config import DEFAULT_PROVIDERS


def fetch_pollinations_free_models(
    timeout: float = 5.0,
    transport: Optional[httpx.BaseTransport] = None,
) -> List[Dict[str, Any]]:
    """Fetches currently available keyless anonymous models from Pollinations."""
    results: List[Dict[str, Any]] = []
    client_kwargs: Dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport
    try:
        with httpx.Client(**client_kwargs) as client:
            res = client.get(
                "https://text.pollinations.ai/models",
                headers={"User-Agent": "Quantro/2.0"},
            )
        if res.status_code == 200:
            data = res.json()
            if isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name")
                    if not name:
                        continue
                    results.append(
                        {
                            "provider": "free",
                            "model": name,
                            "display": item.get("description") or name,
                            "keyless": True,
                            "tools": bool(item.get("tools", True)),
                            "reasoning": bool(item.get("reasoning", False)),
                        }
                    )
    except Exception:
        pass
    return results


def fetch_openrouter_free_models(
    timeout: float = 6.0,
    transport: Optional[httpx.BaseTransport] = None,
) -> List[Dict[str, Any]]:
    """Fetches currently active :free models from OpenRouter's public catalog."""
    results: List[Dict[str, Any]] = []
    client_kwargs: Dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport
    try:
        with httpx.Client(**client_kwargs) as client:
            res = client.get(
                "https://openrouter.ai/api/v1/models",
                headers={"User-Agent": "Quantro/2.0"},
            )
        if res.status_code == 200:
            data = res.json().get("data", [])
            for item in data:
                mid = item.get("id", "")
                if mid.endswith(":free") or mid == "openrouter/free":
                    params = item.get("supported_parameters") or []
                    results.append(
                        {
                            "provider": "openrouter",
                            "model": mid,
                            "display": item.get("name") or mid,
                            "keyless": False,
                            "tools": "tools" in params,
                            "reasoning": "reasoning" in params or "reasoning" in mid.lower(),
                        }
                    )
    except Exception:
        pass
    return results


def fetch_opencode_zen_free_models(
    timeout: float = 5.0,
    transport: Optional[httpx.BaseTransport] = None,
) -> List[Dict[str, Any]]:
    """Fetches free models listed on OpenCode Zen's public catalog."""
    results: List[Dict[str, Any]] = []
    client_kwargs: Dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport
    try:
        with httpx.Client(**client_kwargs) as client:
            res = client.get(
                "https://opencode.ai/zen/v1/models",
                headers={"User-Agent": "Quantro/2.0"},
            )
        if res.status_code == 200:
            data = res.json().get("data", [])
            for item in data:
                mid = item.get("id", "")
                if not mid:
                    continue
                if "free" in mid.lower() or mid == "big-pickle":
                    results.append(
                        {
                            "provider": "opencode",
                            "model": mid,
                            "display": item.get("name") or mid,
                            "keyless": False,
                            "tools": True,
                            "reasoning": "reasoning" in str(item.get("description", "")).lower(),
                        }
                    )
    except Exception:
        pass
    return results


def fetch_ollama_local_models(
    base_url: str = "http://localhost:11434",
    timeout: float = 1.5,
    transport: Optional[httpx.BaseTransport] = None,
) -> List[Dict[str, Any]]:
    """Detects locally installed Ollama models (100% keyless, offline, free)."""
    results: List[Dict[str, Any]] = []
    client_kwargs: Dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport
    try:
        with httpx.Client(**client_kwargs) as client:
            res = client.get(f"{base_url.rstrip('/')}/api/tags")
        if res.status_code == 200:
            for item in res.json().get("models", []):
                name = item.get("name")
                if name:
                    results.append(
                        {
                            "provider": "ollama",
                            "model": name,
                            "display": f"{name} (Local Ollama)",
                            "keyless": True,
                            "tools": True,
                            "reasoning": "r1" in name.lower() or "reason" in name.lower(),
                        }
                    )
    except Exception:
        pass
    return results


def get_builtin_free_models() -> List[Dict[str, Any]]:
    """Returns deterministic built-in free model catalog (works offline)."""
    catalog: List[Dict[str, Any]] = []
    for p_id, info in DEFAULT_PROVIDERS.items():
        free_list = info.get("free_models", [])
        keyless = not info.get("requires_api_key", True)
        for model_id in free_list:
            catalog.append(
                {
                    "provider": p_id,
                    "model": model_id,
                    "display": f"{info['name']} · {model_id}",
                    "keyless": keyless,
                    "tools": True,
                    "reasoning": any(k in model_id.lower() for k in ("fast", "r1", "reason", "pickle", "ultra")),
                }
            )
    return catalog


def discover_free_models(
    live: bool = True,
    timeout: float = 5.0,
    transport: Optional[httpx.BaseTransport] = None,
) -> List[Dict[str, Any]]:
    """
    Aggregates all free models, merging live provider catalogs with built-in fallbacks.
    Keyless providers ('free', 'ollama') are always listed first.
    """
    seen = set()
    merged: List[Dict[str, Any]] = []

    def _add(items: List[Dict[str, Any]]) -> None:
        for item in items:
            key = (item["provider"], item["model"])
            if key not in seen:
                seen.add(key)
                merged.append(item)

    if live:
        _add(fetch_pollinations_free_models(timeout=timeout, transport=transport))
        _add(fetch_ollama_local_models(timeout=min(1.5, timeout), transport=transport))
        _add(fetch_openrouter_free_models(timeout=timeout, transport=transport))
        _add(fetch_opencode_zen_free_models(timeout=timeout, transport=transport))

    _add(get_builtin_free_models())

    # Sort keyless providers first, preserving relative order inside each group
    merged.sort(key=lambda x: (0 if x.get("keyless") else 1))
    return merged
