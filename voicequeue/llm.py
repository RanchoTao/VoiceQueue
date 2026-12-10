"""Any OpenAI-compatible chat endpoint (DeepSeek, Qwen, Moonshot, OpenRouter, Ollama...).

Without a key it falls back to a deterministic demo writer so the whole app can be tried offline.
"""
from __future__ import annotations

import json
import random
import re
import urllib.error
import urllib.request
from typing import Any

from .config import Secrets


class LLMError(RuntimeError):
    pass


def chat(secrets: Secrets, system: str, user: str, *, temperature: float = 0.9,
         timeout: float = 120) -> str:
    if not secrets.has_llm:
        return _demo(user)
    url = secrets.llm_base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions" if url.endswith("/v1") or "deepseek" in url else "/v1/chat/completions"
    body = json.dumps({
        "model": secrets.llm_model,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {secrets.llm_api_key}",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise LLMError(f"模型接口返回 {exc.code}：{exc.read()[:300].decode(errors='replace')}") from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"连不上模型接口：{exc.reason}") from exc
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise LLMError(f"模型返回格式不对：{str(data)[:300]}") from exc


def parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise LLMError("模型没有返回 JSON")
    return json.loads(text[start:end + 1])


# ---------- offline demo writer ----------
_DEMO = {
    "short": [
        "今天又一次发现：把问题写清楚，问题就解决了一半。",
        "工具越来越强，真正稀缺的变成了“知道自己想要什么”。",
        "周末的计划：什么都不计划。",
        "读论文最快的方法：先看图，再看结论，最后才看摘要。",
    ],
    "long": [
        "很多人说 AI 会让学习变得没必要。我的看法相反：它让“背下来”变得没必要，但让“看懂结构”变得更重要。"
        "你得知道该问什么、答案对不对、它在整个知识里处在什么位置。这三件事，模型替不了你。",
    ],
    "reply": ["说得有道理，但前提是数据本身没有选择偏差。如果样本只来自成功的人，结论就得打个折。"],
    "quote": ["这条值得多看两遍。真正的门槛从来不是工具，而是愿不愿意把一件事做完。"],
}


def _demo(prompt: str) -> str:
    m = re.search(r"本批稿件类型：([a-z, ]+)", prompt)
    kinds = [k.strip() for k in (m.group(1) if m else "short").split(",") if k.strip()]
    rng = random.Random(prompt)
    return json.dumps({"drafts": [
        {"kind": k, "text": "【演示】" + rng.choice(_DEMO.get(k, _DEMO["short"]))} for k in kinds
    ]}, ensure_ascii=False)
