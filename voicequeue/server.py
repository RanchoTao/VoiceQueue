"""Local web app. Binds to 127.0.0.1 only."""
from __future__ import annotations

import json
import re
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import llm, scheduler, writer, xapi
from .config import Secrets, Settings
from .store import Store, now

STATIC = Path(__file__).parent / "static"


class App:
    def __init__(self, data_dir: Path, secrets: Secrets) -> None:
        self.data_dir = data_dir
        self.settings_path = data_dir / "settings.json"
        self.settings = Settings.load(self.settings_path)
        self.secrets = secrets
        self.store = Store(data_dir / "voicequeue.db")
        self.lock = threading.Lock()
        self.worker = scheduler.Worker(self.store, lambda: self.settings, secrets)

    # ---------- views ----------
    def view(self, p: dict[str, Any]) -> dict[str, Any]:
        p = dict(p)
        p["length"] = writer.weighted_len(p["text"])
        p["limit"] = writer.limit_for(p["kind"], self.settings)
        if p["kind"] in ("reply", "quote"):
            p["intent"] = xapi.intent_url(p["kind"], p["text"], p["target"])
        return p

    def state(self) -> dict[str, Any]:
        st = self.store
        return {
            "writer": self.secrets.llm_model if self.secrets.has_llm else "",
            "x_connected": self.secrets.has_x,
            "settings": self.settings.__dict__,
            "counts": st.counts(),
            "samples": len(st.samples("archive", "paste")),
            "learned": len(st.samples("approved")),
            "error": self.worker.last_error,
            "queue": [self.view(p) for p in st.posts("review")],
            "scheduled": [self.view(p) for p in st.posts("approved")],
            "done": [self.view(p) for p in st.posts("sent", "failed", "unknown", limit=60)],
            "rejected": [self.view(p) for p in st.posts("rejected", limit=40)],
        }

    # ---------- actions ----------
    def handle(self, method: str, path: str, body: dict[str, Any]) -> Any:
        st, s = self.store, self.settings
        if method == "GET" and path == "/api/state":
            return self.state()
        if method == "GET" and path == "/api/samples":
            return st.samples("archive", "paste", "approved")
        if method == "POST" and path == "/api/write":
            kinds = body.get("kinds") or ["short"]
            target = str(body.get("target", "")).strip()
            if any(k in ("reply", "quote") for k in kinds) and not (target or body.get("target_text")):
                raise ValueError("回复和引用需要原帖链接或原帖内容")
            return writer.write(st, s, self.secrets, kinds, idea=str(body.get("idea", "")).strip(),
                                target=target, target_text=str(body.get("target_text", "")).strip())
        if method == "POST" and path == "/api/samples":
            texts = writer.parse_archive(str(body.get("text", "")))
            added = sum(st.add_sample(t, "archive" if body.get("archive") else "paste") for t in texts)
            return {"added": added, "found": len(texts)}
        if method == "POST" and path == "/api/settings":
            s.update(body)
            s.save(self.settings_path)
            return s.__dict__
        if method == "DELETE" and (m := re.fullmatch(r"/api/samples/(\w+)", path)):
            st.delete_sample(m.group(1))
            return {"ok": True}
        m = re.fullmatch(r"/api/posts/(\w+)/([\w-]+)", path)
        if method == "POST" and m:
            pid, action = m.groups()
            post = st.get(pid)
            if action == "approve":
                if post["status"] != "review":
                    raise ValueError("只有待审的稿子能批准")
                if writer.weighted_len(post["text"]) > writer.limit_for(post["kind"], s):
                    raise ValueError("超长了，先改短")
                return self.view(scheduler.approve(st, s, pid))
            if action == "reject":
                return self.view(st.update(pid, status="rejected", reason=str(body.get("reason", ""))[:200], due_at=""))
            if action == "edit":
                text = str(body.get("text", "")).strip()
                if not text:
                    raise ValueError("不能是空的")
                return self.view(st.update(pid, text=text))
            if action == "rewrite":
                return self.view(writer.rewrite(st, s, self.secrets, pid, str(body.get("instruction", ""))))
            if action == "back":   # unschedule / restore to the review queue
                return self.view(st.update(pid, status="review", due_at="", error=""))
            if action == "sent-by-hand":
                return self.view(st.update(pid, status="sent", sent_at=now(),
                                           remote_id="manual"))
            if action == "now":    # move to the front: send at the next check
                if post["status"] != "approved" or post["kind"] in ("reply", "quote"):
                    raise ValueError("只有已排期的帖子能立即发")
                return self.view(st.update(pid, due_at=now()))
            if action == "resolve":   # author checked X by hand after an unknown result
                return self.view(st.update(pid, status="sent" if body.get("sent") else "failed"))
        raise LookupError(path)


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # quiet
            pass

        def _send(self, code: int, payload: Any, ctype: str = "application/json") -> None:
            data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if "text" in ctype or "json" in ctype else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _dispatch(self, method: str) -> None:
            path = self.path.split("?")[0]
            if method == "GET" and path in ("/", "/index.html"):
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html")
            if method == "GET" and path == "/favicon.svg":
                return self._send(200, (STATIC / "favicon.svg").read_bytes(), "image/svg+xml")
            # Custom header forces a CORS preflight, which we never grant: other sites can't drive this app.
            if method != "GET" and self.headers.get("X-VQ") != "1":
                return self._send(403, {"error": "forbidden"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                with app.lock:
                    result = app.handle(method, path, body)
                self._send(200, result)
            except LookupError:
                self._send(404, {"error": "not found"})
            except (ValueError, llm.LLMError, RuntimeError) as exc:
                self._send(400, {"error": str(exc)})

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def do_DELETE(self) -> None:
            self._dispatch("DELETE")

    return Handler


def serve(data_dir: Path, port: int = 8765, open_browser: bool = True) -> None:
    app = App(data_dir, Secrets.from_env())
    app.worker.start()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    url = f"http://127.0.0.1:{port}"
    print(f"VoiceQueue 已启动：{url}")
    print(f"  写手：{app.secrets.llm_model if app.secrets.has_llm else '演示模式（没有设置 VQ_LLM_API_KEY）'}")
    print(f"  发送：{'X 已连接' if app.secrets.has_x else '演示模式（没有设置 X 密钥，不会真的发出去）'}")
    print("  按 Ctrl+C 退出")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.worker.stop.set()
        httpd.server_close()
