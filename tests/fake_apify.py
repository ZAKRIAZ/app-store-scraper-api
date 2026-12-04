"""A small stand-in for the Apify API, served on 127.0.0.1 so the tests never touch the network.

It answers the three calls the client makes - start a run, read the run, read dataset items -
and records every request so the tests can check paths, query strings, headers and bodies.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

TOKEN = "test-token-not-real"


class FakeApify:
    def __init__(self, items: Optional[List[Dict[str, Any]]] = None, *,
                 final_status: str = "SUCCEEDED", status_message: str = "Done.",
                 polls_before_finish: int = 1, never_finish: bool = False,
                 start_error: Optional[Tuple[int, str, str]] = None,
                 dataset_failures: int = 0) -> None:
        self.items = list(items or [])
        self.final_status = final_status
        self.status_message = status_message
        self.polls_before_finish = polls_before_finish
        self.never_finish = never_finish
        self.start_error = start_error
        self.dataset_failures = dataset_failures
        self.requests: List[Dict[str, Any]] = []
        self.runs: Dict[str, Dict[str, Any]] = {}
        self._polls: Dict[str, int] = {}
        self._lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_class())
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v2"

    def __enter__(self) -> "FakeApify":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()

    def calls(self, method: str, prefix: str) -> List[Dict[str, Any]]:
        return [r for r in self.requests if r["method"] == method and r["path"].startswith(prefix)]

    # -- request handling --------------------------------------------------------------------

    def _handler_class(self) -> type:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:   # keep the test output quiet
                pass

            def do_GET(self) -> None:
                fake._handle(self, "GET")

            def do_POST(self) -> None:
                fake._handle(self, "POST")

        return Handler

    def _send(self, handler: BaseHTTPRequestHandler, code: int, payload: Any,
              headers: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            handler.send_header(key, value)
        handler.end_headers()
        handler.wfile.write(body)

    def _error(self, handler: BaseHTTPRequestHandler, code: int, kind: str, message: str) -> None:
        self._send(handler, code, {"error": {"type": kind, "message": message}})

    def _handle(self, handler: BaseHTTPRequestHandler, method: str) -> None:
        parsed = urlparse(handler.path)
        query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        length = int(handler.headers.get("Content-Length") or 0)
        raw = handler.rfile.read(length) if length else b""
        body = json.loads(raw.decode("utf-8")) if raw.strip() else None
        with self._lock:
            self.requests.append({"method": method, "path": parsed.path, "query": query,
                                  "raw_url": handler.path, "headers": dict(handler.headers),
                                  "body": body})
        if handler.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._error(handler, 401, "user-or-token-not-found",
                               "User was not found or authentication token is not valid")
        parts = [p for p in parsed.path.split("/") if p]
        # POST /v2/actors/{actor}/runs  (and the older /v2/acts/{actor}/runs)
        if method == "POST" and len(parts) == 4 and parts[1] in ("actors", "acts") \
                and parts[3] == "runs":
            if self.start_error:
                code, kind, message = self.start_error
                return self._error(handler, code, kind, message)
            return self._send(handler, 201, {"data": self._new_run(parts[2])})
        if method == "GET" and len(parts) == 3 and parts[1] == "actor-runs":
            run = self.runs.get(parts[2])
            if run is None:
                return self._error(handler, 404, "record-not-found", "Actor run was not found")
            with self._lock:
                self._polls[parts[2]] = self._polls.get(parts[2], 0) + 1
                polls = self._polls[parts[2]]
            if not self.never_finish and polls >= self.polls_before_finish:
                run.update(status=self.final_status, statusMessage=self.status_message,
                           finishedAt="2026-12-04T12:00:05.000Z")
            else:
                run.update(status="RUNNING")
            return self._send(handler, 200, {"data": run})
        if method == "GET" and len(parts) == 4 and parts[1] == "datasets" and parts[3] == "items":
            if self.dataset_failures > 0:
                self.dataset_failures -= 1
                return self._error(handler, 503, "server-error", "Try again")
            offset = int(query.get("offset") or 0)
            limit = int(query.get("limit") or len(self.items) or 1)
            page = self.items[offset:offset + limit]
            headers = {"X-Apify-Pagination-Offset": str(offset),
                       "X-Apify-Pagination-Limit": str(limit),
                       "X-Apify-Pagination-Count": str(len(page)),
                       "X-Apify-Pagination-Total": str(len(self.items)),
                       "X-Apify-Pagination-Desc": "false"}
            return self._send(handler, 200, page, headers)
        return self._error(handler, 404, "page-not-found", f"No route for {method} {parsed.path}")

    def _new_run(self, actor: str) -> Dict[str, Any]:
        with self._lock:
            number = len(self.runs) + 1
            run = {"id": f"run{number}", "actId": actor, "status": "READY",
                   "defaultDatasetId": f"dataset{number}",
                   "consoleUrl": f"https://console.apify.com/view/runs/run{number}",
                   "startedAt": "2026-12-04T12:00:00.000Z", "finishedAt": None}
            self.runs[run["id"]] = run
            return dict(run)
