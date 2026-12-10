"""Post to X with OAuth 1.0a user context. Standard library only.

Replies and quotes are not sent through the API: X restricts API replies and charges more for
them, and they read better when sent by hand. The app opens X's own compose window instead.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets as _secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import Secrets

POST_URL = "https://api.x.com/2/tweets"
STATUS_ID = re.compile(r"(?:twitter|x)\.com/[^/]+/status(?:es)?/(\d+)")


class Unknown(RuntimeError):
    """The request may or may not have reached X. Never retried automatically."""


class Rejected(RuntimeError):
    """X answered and refused. Safe to fix and try again."""


def _q(s: str) -> str:
    return urllib.parse.quote(s, safe="~")


def oauth_header(method: str, url: str, s: Secrets, *, nonce: str | None = None,
                 timestamp: str | None = None) -> str:
    params = {
        "oauth_consumer_key": s.x_api_key,
        "oauth_nonce": nonce or _secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": timestamp or str(int(time.time())),
        "oauth_token": s.x_access_token,
        "oauth_version": "1.0",
    }
    # JSON bodies are not part of the signature base string.
    base = "&".join([method.upper(), _q(url), _q("&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(params.items())))])
    key = f"{_q(s.x_api_secret)}&{_q(s.x_access_secret)}"
    sig = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    params["oauth_signature"] = sig
    return "OAuth " + ", ".join(f'{_q(k)}="{_q(v)}"' for k, v in sorted(params.items()))


def post(text: str, s: Secrets, *, timeout: float = 30) -> str:
    """Publish one post and return its id."""
    body = json.dumps({"text": text}).encode()
    req = urllib.request.Request(POST_URL, data=body, method="POST", headers={
        "Authorization": oauth_header("POST", POST_URL, s),
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data: dict[str, Any] = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:400].decode(errors="replace")
        if exc.code >= 500:
            raise Unknown(f"X 返回 {exc.code}，不确定是否已发出：{detail}") from exc
        raise Rejected(f"X 拒绝了（{exc.code}）：{detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Unknown(f"网络中断，不确定是否已发出：{exc}") from exc
    try:
        return str(data["data"]["id"])
    except (KeyError, TypeError) as exc:
        raise Unknown(f"X 的回执看不懂：{str(data)[:300]}") from exc


def intent_url(kind: str, text: str, target: str) -> str:
    """X's own compose window, prefilled. Free and needs no API key."""
    m = STATUS_ID.search(target or "")
    q: dict[str, str] = {"text": text}
    if kind == "reply" and m:
        q["in_reply_to"] = m.group(1)
    elif kind == "quote" and target:
        q["url"] = target
    return "https://x.com/intent/post?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
