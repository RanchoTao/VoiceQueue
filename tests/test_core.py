import json
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from voicequeue import scheduler, writer, xapi
from voicequeue.config import Secrets, Settings
from voicequeue.server import App, make_handler
from voicequeue.store import Store

DEMO = Secrets("https://api.deepseek.com", "", "deepseek-chat", "", "", "", "")


@pytest.fixture
def store():
    return Store(":memory:")


def test_weighted_len_counts_cjk_double():
    assert writer.weighted_len("abc") == 3
    assert writer.weighted_len("你好") == 4
    assert writer.weighted_len("看 https://example.com/x") == 2 + 1 + 23


def test_parse_archive_tweets_js():
    raw = 'window.YTD.tweets.part0 = ' + json.dumps([
        {"tweet": {"full_text": "第一条自己的话"}},
        {"tweet": {"full_text": "RT @a: 转发的不要"}},
        {"tweet": {"full_text": "@bob @carl 回复也算我的语气 https://t.co/x"}},
    ], ensure_ascii=False)
    assert writer.parse_archive(raw) == ["第一条自己的话", "回复也算我的语气"]


def test_parse_plain_text():
    assert writer.parse_archive("一条\n\n第二条话\n\n\n第三条话") == ["第二条话", "第三条话"]


def test_check_rejects_bad_drafts():
    s = Settings(banned=["内卷"])
    assert writer.check("", "short", s, []) == "空稿"
    assert writer.check("中" * 141, "short", s, []) == "超长"
    assert writer.check("看这个 https://a.b", "short", s, []) == "含链接"
    assert writer.check("综上所述，这很重要", "short", s, []) == "套话"
    assert writer.check("又在内卷了", "short", s, []).startswith("含禁用词")
    assert writer.check("今天天气不错，出去走走", "short", s, ["今天天气不错，出去走走吧"]) == "和最近的稿子太像"
    assert writer.check("一句正常的话", "short", s, []) == ""


def test_long_limit_depends_on_premium():
    assert writer.limit_for("long", Settings(premium=False)) == 280
    assert writer.limit_for("long", Settings(premium=True)) == 25_000


def test_demo_write_puts_drafts_in_review(store):
    r = writer.write(store, Settings(), DEMO, ["short", "short", "long"])
    assert len(r["made"]) + len(r["dropped"]) == 3
    assert all(p["status"] == "review" for p in r["made"])


def test_prompt_contains_voice_and_rejections(store):
    store.add_sample("我说话就是这么直接。", "archive")
    p = store.add_post("short", "震撼！AI 时代来临", status="rejected")
    store.update(p["id"], reason="像营销号")
    prompt = writer.build_prompt(store, Settings(persona="学数学的学生"), ["short"], idea="聊聊考试")
    assert "我说话就是这么直接。" in prompt and "像营销号" in prompt
    assert "学数学的学生" in prompt and "聊聊考试" in prompt


def test_slots_respect_windows_gap_and_cap(store):
    s = Settings(windows=[["09:00", "10:00"]], daily_cap=2, min_gap_minutes=30, timezone_offset_hours=0)
    now = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
    times = []
    for _ in range(3):
        p = store.add_post("short", f"帖子{_}")
        t = scheduler.next_slot(store, s, now)
        store.update(p["id"], status="approved", due_at=t.isoformat())
        times.append(t)
    assert all(9 <= t.hour <= 10 for t in times)
    assert times[1] - times[0] >= timedelta(minutes=30)
    assert times[2].date() > times[0].date()      # cap of 2 pushes the third to the next day


def test_send_due_demo_and_unknown_is_not_retried(store):
    s = Settings(daily_cap=5)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    a = store.add_post("short", "演示发送", status="approved")
    store.update(a["id"], due_at=past)
    scheduler.send_due(store, s, DEMO)
    assert store.get(a["id"])["status"] == "sent"

    live = Secrets("", "", "", "k", "s", "t", "ts")
    b = store.add_post("short", "网络会断", status="approved")
    store.update(b["id"], due_at=past)
    calls = []

    def flaky(text, secrets):
        calls.append(text)
        raise xapi.Unknown("timeout")
    scheduler.send_due(store, s, live, poster=flaky)
    scheduler.send_due(store, s, live, poster=flaky)
    assert store.get(b["id"])["status"] == "unknown"
    assert calls == ["网络会断"]                    # tried exactly once


def test_replies_are_never_sent_by_api(store):
    s = Settings()
    p = store.add_post("reply", "有道理", target="https://x.com/a/status/42")
    approved = scheduler.approve(store, s, p["id"])
    assert approved["due_at"] == ""
    assert "in_reply_to=42" in xapi.intent_url("reply", "有道理", p["target"])


def test_oauth_signature_matches_oauthlib():
    # Expected value computed with oauthlib for the same inputs.
    s = Secrets("", "", "", "ck", "cs", "at", "as")
    h = xapi.oauth_header("POST", "https://api.x.com/2/tweets", s, nonce="abc", timestamp="1700000000")
    assert 'oauth_signature="0EATuXR1T%2FXNrTVpyg0HO3xEmsM%3D"' in h


def test_http_api_end_to_end(tmp_path: Path):
    app = App(tmp_path, DEMO)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path, body=None, header=True):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET",
                                     headers={"X-VQ": "1"} if header else {})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    assert call("/api/samples", {"text": "我自己的第一条\n\n我自己的第二条"})["added"] == 2
    made = call("/api/write", {"kinds": ["short", "short"]})["made"]
    assert made
    pid = made[0]["id"]
    assert call(f"/api/posts/{pid}/approve", {})["status"] == "approved"
    state = call("/api/state")
    assert state["learned"] == 1 and len(state["scheduled"]) == 1
    with pytest.raises(urllib.error.HTTPError) as e:
        call("/api/write", {"kinds": ["short"]}, header=False)    # no custom header: refused
    assert e.value.code == 403
    httpd.shutdown()
