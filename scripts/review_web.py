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
from app.code_agent.callgraph import extract_call_graph
from app.code_agent.memory import ConversationMemory
from app.code_agent.project_review import ProjectReview, review_buffers
from app.code_agent.reporter import render_html_report, render_markdown_report, render_sarif_report
from app.code_agent.provider import (
    AntigravityCLIProvider,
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
        provider = build_provider()
        mode = (
            "本地静态分析"
            if isinstance(provider, FakeCodeAgentProvider)
            else "模型已配置 · 源码将发送至模型服务"
        )
        if isinstance(provider, CodexCLIProvider):
            mode = "Codex CLI · 分析时源码将发送至云端"
        elif isinstance(provider, AntigravityCLIProvider):
            mode = "Antigravity CLI · 分析时源码将发送至云端"
        self.send_body(page.replace("{{mode}}", mode).encode(), "text/html")

    def do_POST(self):
        host = self.headers.get("Host") or ""
        expected_host = f"127.0.0.1:{self.server.server_port}"
        bind_host = self.server.server_address[0]
        host_ok = (host == expected_host) if bind_host == "127.0.0.1" else bool(host)
        if (
            self.path not in {"/review", "/project", "/call-graph", "/export"}
            or not host_ok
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
            if self.path == "/call-graph":
                payload = json.loads(raw)
                code = payload.get("code", "")
                if not isinstance(code, str) or not code.strip():
                    raise ValueError("empty code")
                graph = extract_call_graph(code)
                return self.send_body(json.dumps(graph, ensure_ascii=False).encode())
            if self.path == "/export":
                payload = json.loads(raw)
                fmt = payload.get("format", "markdown")
                filename = str(payload.get("filename") or "input.py")[:120]
                req = CodeAgentRequest(
                    task=payload.get("task", "review"),
                    code=payload.get("code", ""),
                    session_id=payload.get("session_id", "web-export"),
                )
                result = asyncio.run(CodeReviewAgent(memory=ConversationMemory()).run(req))
                if fmt == "sarif":
                    sarif = render_sarif_report(result, filename=filename)
                    return self.send_body(json.dumps(sarif, ensure_ascii=False, indent=2).encode())
                if fmt == "html":
                    html_doc = render_html_report(result, filename=filename)
                    return self.send_body(html_doc.encode(), mime="text/html")
                graph = None
                try:
                    graph = extract_call_graph(req.code)
                except SyntaxError:
                    graph = None
                md = render_markdown_report(result, filename=filename, call_graph=graph)
                return self.send_body(md.encode(), mime="text/markdown")
            req = CodeAgentRequest.model_validate_json(raw)
            result = asyncio.run(CodeReviewAgent(memory=ConversationMemory()).run(req))
            self.send_body(result.model_dump_json().encode())
        except (ValueError, ValidationError, RuntimeError, SyntaxError):
            self.send_body(
                '{"error":"请检查源码是否有效，长度上限为 10 万字符。"}'.encode(),
                status=400,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), ReviewHandler) as server:
        print(f"http://{args.host}:{server.server_port}", flush=True)
        server.serve_forever()
