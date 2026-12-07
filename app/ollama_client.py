"""Thin client for the local Ollama server (Gemma 4 + embedding model)."""
import base64
import json
import re

import requests

import config


class OllamaError(RuntimeError):
    pass


_THOUGHT_RE = re.compile(r"<\|?channel\|?>.*?<\|?/?channel\|?>", re.S)


def _clean(text: str) -> str:
    """Remove any thinking blocks Gemma 4 may emit before the final answer."""
    text = _THOUGHT_RE.sub("", text or "")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return text.strip()


def _post(path, payload):
    try:
        r = requests.post(f"{config.OLLAMA_URL}{path}", json=payload, timeout=config.REQUEST_TIMEOUT)
    except requests.ConnectionError as e:
        raise OllamaError(
            "Cannot reach Ollama at %s. Is Ollama running? (Start it from the Start menu.)"
            % config.OLLAMA_URL
        ) from e
    if r.status_code != 200:
        raise OllamaError(f"Ollama error {r.status_code}: {r.text[:300]}")
    return r.json()


def chat(messages, json_mode=False, images=None, model=None):
    """Send a chat request. Returns the reply text (or parsed dict when json_mode)."""
    msgs = [dict(m) for m in messages]
    if images:
        msgs[-1]["images"] = [base64.b64encode(img).decode() for img in images]
    payload = {
        "model": model or config.LLM_MODEL,
        "messages": msgs,
        "stream": False,
        "think": False,
        "options": {"temperature": config.TEMPERATURE, "num_ctx": config.NUM_CTX},
    }
    if json_mode:
        payload["format"] = "json"
    try:
        data = _post("/api/chat", payload)
    except OllamaError as e:
        # Some model builds do not accept the "think" flag; retry without it.
        if "think" in str(e).lower():
            payload.pop("think", None)
            data = _post("/api/chat", payload)
        else:
            raise
    text = _clean(data.get("message", {}).get("content", ""))
    if not json_mode:
        return text
    return parse_json(text)


def parse_json(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return {"_raw": text}


def embed(texts):
    """Return a list of embedding vectors for the given texts."""
    if not texts:
        return []
    out = []
    for i in range(0, len(texts), 16):
        batch = texts[i : i + 16]
        data = _post("/api/embed", {"model": config.EMBED_MODEL, "input": batch})
        out.extend(data["embeddings"])
    return out


def status():
    """Check Ollama is up and which of the required models are installed."""
    try:
        r = requests.get(f"{config.OLLAMA_URL}/api/tags", timeout=5)
        names = [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return {"ok": False, "models": [], "llm": False, "embed": False}

    def has(model):
        base = model if ":" in model else model + ":latest"
        return any(n == model or n == base for n in names)

    return {
        "ok": True,
        "models": names,
        "llm": has(config.LLM_MODEL),
        "embed": has(config.EMBED_MODEL),
    }
