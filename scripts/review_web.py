"""Local-only interface. No filesystem routes or persistent web sessions."""

import argparse
import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(
        "需要 Python 3.10 或更高版本，当前为 "
        + sys.version.split()[0]
        + "。请用 python3.12 -m venv .venv 重新创建虚拟环境。"
    )

from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.project_review import ProjectReview, review_buffers
from app.code_agent.provider import (
    CodexCLIProvider,
    FakeCodeAgentProvider,
    build_provider,
)
from pydantic import ValidationError


class ReviewHandler(BaseHTTPRequestHandler):
    def send_body(self, content, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path == "/review.js":
            return self.send_body(
                Path(__file__).with_name("review.js").read_bytes(), "text/javascript"
            )
        if self.path != "/":
            return self.send_error(404)
        page = Path(__file__).with_name("review.html").read_text(encoding="utf8")
        mode = (
            "本地静态分析"
            if isinstance(build_provider(), FakeCodeAgentProvider)
            else "模型已配置 · 源码将发送至模型服务"
        )
        if isinstance(build_provider(), CodexCLIProvider):
            mode = "Codex CLI · 分析时源码将发送至云端"
        self.send_body(page.replace("{{mode}}", mode).encode(), "text/html")

    def do_POST(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if (
            self.path not in {"/review", "/project"}
            or self.headers.get("Host") != host
            or self.headers.get("Origin") != "http://" + host
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1400000:
                return self.send_error(413)
            raw = self.rfile.read(size)
            if self.path == "/project":
                project = ProjectReview.model_validate_json(raw)
                data = asyncio.run(review_buffers(project))
                return self.send_body(json.dumps(data, ensure_ascii=False).encode())
            req = CodeAgentRequest.model_validate_json(raw)
            result = asyncio.run(CodeReviewAgent(memory=ConversationMemory()).run(req))
            self.send_body(result.model_dump_json().encode())
        except (ValueError, ValidationError, RuntimeError):
            self.send_body(
                '{"error":"请检查源码是否有效，长度上限为 10 万字符。"}'.encode(),
                status=400,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), ReviewHandler) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
