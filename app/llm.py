"""大模型能力层：统一封装豆包（火山方舟）/ OpenAI 兼容接口。

- 未配置密钥或调用失败时，上层会回退到本地规则生成器，保证系统可离线演示。
"""

from __future__ import annotations

import json
import time

import requests

from . import config


class LLMError(RuntimeError):
    pass


def _endpoint(provider: str) -> tuple[str, str, dict]:
    if provider == "doubao":
        url = f"{config.ARK_BASE_URL.rstrip('/')}/chat/completions"
        key, model = config.ARK_API_KEY, config.ARK_MODEL
    elif provider == "openai":
        url = f"{config.OPENAI_BASE_URL.rstrip('/')}/chat/completions"
        key, model = config.OPENAI_API_KEY, config.OPENAI_MODEL
    else:
        raise LLMError(f"未知的大模型提供方：{provider}")
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    return url, model, headers


def available(provider: str | None = None) -> bool:
    return config.provider_ready(provider)


def chat(system: str, user: str, temperature: float = 0.7, max_tokens: int = 1200,
         provider: str | None = None, retries: int = 2) -> dict:
    """调用大模型，返回 {text, provider, model, elapsed, tokens}。"""
    provider = (provider or config.LLM_PROVIDER).lower()
    if not config.provider_ready(provider):
        raise LLMError(f"provider {provider} 未配置密钥")
    url, model, headers = _endpoint(provider)
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    last_err = None
    for attempt in range(retries + 1):
        started = time.time()
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=60)
            if resp.status_code >= 400:
                raise LLMError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {}) or {}
            return {
                "text": text,
                "provider": provider,
                "model": data.get("model", model),
                "elapsed": round(time.time() - started, 2),
                "tokens": usage.get("total_tokens", 0),
            }
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(1.2 * (attempt + 1))
    raise LLMError(f"调用大模型失败：{last_err}")


def _extract_json(text: str):
    """从模型输出中稳健地抽取 JSON（兼容 ```json 代码块与前后废话）。"""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                obj, _ = decoder.raw_decode(text[i:])
                return obj
            except json.JSONDecodeError:
                continue
    raise LLMError("模型输出中未找到合法 JSON")


def chat_json(system: str, user: str, temperature: float = 0.7, max_tokens: int = 1600,
              provider: str | None = None) -> tuple[dict | list, dict]:
    res = chat(system, user, temperature=temperature, max_tokens=max_tokens, provider=provider)
    return _extract_json(res["text"]), res
