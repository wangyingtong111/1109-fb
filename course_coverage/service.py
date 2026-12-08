"""Small loopback annotation service with bounded request/memory use.

The service exposes ``POST /annotate`` with a JSON body of the form::

    {"source": "<coq text>", "targets": ["Module.lemma"], "range": [10, 20],
     "limits": {"timeout_seconds": 10}}

or ``{"path": "course/foo.v", ...}``.  Request bodies, source size, command
count, subprocess time and compiler output are all capped.  The server is
stdlib-only and binds to loopback by default.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from .analyzer import analyze_source
from .cache import PrefixCache
from .coq_runner import CoqChecker, find_coqc
from .model import CoverageLimitError, Limits


class AnnotationService:
    """Reusable annotation backend with a shared content-addressed cache."""

    def __init__(
        self,
        *,
        cache_dir: Optional[str | Path] = None,
        coqc: Optional[str] = None,
        limits: Optional[Limits] = None,
        use_cache: bool = True,
    ) -> None:
        self.limits = limits or Limits()
        self.cache = PrefixCache(cache_dir=cache_dir, enabled=use_cache)
        self.coqc_path = find_coqc(coqc)
        self._checker: Optional[CoqChecker] = None
        self._checker_lock = threading.Lock()

    def _checker_for(self, limits: Limits) -> CoqChecker:
        with self._checker_lock:
            if self._checker is None:
                self._checker = CoqChecker(
                    coqc=self.coqc_path,
                    timeout_seconds=limits.timeout_seconds,
                    max_output_bytes=limits.max_output_bytes,
                )
            return self._checker

    def handle(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise CoverageLimitError("Request body must be a JSON object.")
        request_limits = self.limits.clamped_for_service(payload.get("limits"))
        targets = payload.get("targets") or []
        if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
            raise CoverageLimitError("'targets' must be a list of strings.")
        line_range = payload.get("range")

        source = payload.get("source")
        source_path = payload.get("path")
        if source is None and source_path:
            path = Path(str(source_path))
            raw = path.read_bytes()
            if len(raw) > request_limits.max_source_bytes:
                raise CoverageLimitError(
                    f"File {path} is {len(raw)} bytes; limit is "
                    f"{request_limits.max_source_bytes}."
                )
            source = raw.decode("utf-8-sig")
            source_path = str(path)
        if not isinstance(source, str):
            raise CoverageLimitError("Provide 'source' (string) or 'path' (string).")
        if len(source.encode("utf-8")) > request_limits.max_source_bytes:
            raise CoverageLimitError(
                f"Source exceeds max_source_bytes={request_limits.max_source_bytes}."
            )

        return analyze_source(
            source,
            targets=targets,
            range=line_range,
            limits=request_limits,
            checker=self._checker_for(request_limits),
            cache=self.cache,
            source_path=source_path,
        )

    def health(self) -> dict[str, Any]:
        try:
            version = self._checker_for(self.limits).version()
            return {"ok": True, "coqc": self.coqc_path, "version": version.splitlines()[0]}
        except Exception as exc:  # pragma: no cover - environment dependent
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def make_handler(service: AnnotationService, max_request_bytes: int):
    class Handler(BaseHTTPRequestHandler):
        server_version = "CourseCoverage/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] in ("/healthz", "/health"):
                self._send_json(200, service.health())
                return
            if self.path in ("/", "/index.html"):
                self._send_json(200, {
                    "service": "course_coverage",
                    "endpoints": ["POST /annotate", "GET /healthz"],
                    "annotate_schema": {
                        "source": "Coq source text (or 'path')",
                        "targets": ["qualified or bare declaration names"],
                        "range": "[start_line, end_line]",
                        "limits": "optional per-request caps (only lowered)",
                    },
                })
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] != "/annotate":
                self._send_json(404, {"error": "not_found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "invalid_content_length"})
                return
            if length <= 0:
                self._send_json(400, {"error": "empty_request"})
                return
            if length > max_request_bytes:
                self._send_json(
                    413,
                    {"error": "request_too_large",
                     "message": f"Body {length} bytes exceeds max_request_bytes={max_request_bytes}."},
                )
                return
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": "invalid_json", "message": str(exc)})
                return
            try:
                report = service.handle(payload)
            except CoverageLimitError as exc:
                self._send_json(413, {"error": "limit_exceeded", "message": str(exc)})
            except Exception as exc:  # noqa: BLE001 - report any service failure
                self._send_json(500, {"error": "annotation_failed",
                                      "message": f"{type(exc).__name__}: {exc}"})
            else:
                self._send_json(200, report)

    return Handler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    service: Optional[AnnotationService] = None,
    max_request_bytes: Optional[int] = None,
) -> ThreadingHTTPServer:
    service = service or AnnotationService()
    cap = max_request_bytes or service.limits.max_request_bytes
    handler = make_handler(service, cap)
    return ThreadingHTTPServer((host, port), handler)


def serve(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    cache_dir: Optional[str | Path] = None,
    coqc: Optional[str] = None,
    max_request_bytes: Optional[int] = None,
) -> None:
    service = AnnotationService(cache_dir=cache_dir, coqc=coqc)
    server = create_server(
        host, port, service=service, max_request_bytes=max_request_bytes
    )
    actual_host, actual_port = server.server_address[:2]
    print(f"course_coverage service listening on http://{actual_host}:{actual_port}", flush=True)
    print("POST /annotate with {source|path, targets?, range?, limits?}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
