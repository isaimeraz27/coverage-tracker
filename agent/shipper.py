"""Batched, gzipped, token-authenticated uploader to the §3.7 ingest surface.
Stdlib urllib only; TLS is provided by the server URL (https in production)."""
from __future__ import annotations

import gzip
import json
import time
import secrets
import urllib.request
import urllib.error
from email.utils import parsedate_to_datetime


def _parse_http_date(date_hdr):
    """Parse an HTTP `Date` header ('Sun, 21 Jul 2026 14:00:00 GMT') to epoch seconds, or
    None. Used to measure the agent's clock skew against the server (Root Cause B)."""
    if not date_hdr:
        return None
    try:
        return parsedate_to_datetime(date_hdr).timestamp()
    except Exception:
        return None


def get_config(server_url: str, token: str) -> dict | None:
    """Fetch the dashboard-controlled work-hours window + poll interval."""
    url = server_url.rstrip("/") + "/api/v1/agent-config?token=" + token
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            return json.loads(r.read())
    except (urllib.error.URLError, ValueError):
        return None


def enroll(server_url: str, code: str, hostname: str, disclosure_version=None) -> str | None:
    payload = {"code": code, "hostname": hostname}
    if disclosure_version is not None:
        payload["disclosure_version"] = disclosure_version
    body = json.dumps(payload).encode()
    req = urllib.request.Request(server_url.rstrip("/") + "/api/v1/enroll",
                                 data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read()).get("token")
    except urllib.error.HTTPError:
        return None


class Shipper:
    def __init__(self, server_url: str, token: str, username: str):
        self.base = server_url.rstrip("/")
        self.token = token
        self.username = username
        self.clock_skew_s = 0.0    # local_now - server_now, from the last ship's Date header

    def post(self, events: list[dict]) -> dict:
        envelope = {
            "agent_token": self.token,
            "username": self.username,
            "batch_id": secrets.token_hex(8),
            "events": events,
        }
        raw = gzip.compress(json.dumps(envelope).encode())
        req = urllib.request.Request(
            self.base + "/api/v1/ingest", data=raw,
            headers={"Content-Type": "application/json",
                     "Content-Encoding": "gzip",
                     "Idempotency-Key": envelope["batch_id"]},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            server_epoch = _parse_http_date(r.headers.get("Date"))
            if server_epoch is not None:
                # local minus server: positive = agent clock is ahead. The server flags
                # |skew| > 120s as suspect so bogus-clock machines don't poison the numbers.
                self.clock_skew_s = time.time() - server_epoch
            return json.loads(r.read())

    def post_screenshot(self, image_id: str, blob: bytes) -> dict:
        url = f"{self.base}/api/v1/screenshots?token={self.token}&image_id={image_id}"
        req = urllib.request.Request(url, data=blob,
                                     headers={"Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
