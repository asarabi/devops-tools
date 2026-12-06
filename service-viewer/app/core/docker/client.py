"""Lightweight pure-Python Docker Engine REST API client."""

import http.client
import json
import re
import socket
import urllib.parse
from typing import Any, Dict, Optional, Tuple

from ..config import get_docker_host, get_docker_socket

CONTAINER_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")


def validate_container_id(container_id: str) -> str:
    """Validate Docker container ID or name to prevent API path/query injection."""
    cid = (container_id or "").strip()
    if not CONTAINER_ID_RE.match(cid) or ".." in cid:
        raise ValueError(f"유효하지 않은 컨테이너 ID입니다: {container_id!r}")
    return cid


class UnixSocketHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that communicates over a local UNIX domain socket."""

    def __init__(self, socket_path: str, timeout: float = 10.0):
        super().__init__("localhost", timeout=timeout)
        self.socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)


class DockerClient:
    """Pure-Python Docker Engine HTTP/UNIX-socket client."""

    def __init__(self, socket_path: Optional[str] = None, host: Optional[str] = None):
        self.socket_path = socket_path or get_docker_socket()
        self.host = host if host is not None else get_docker_host()

    def _get_connection(self, timeout: float = 8.0) -> http.client.HTTPConnection:
        if self.host:
            if self.host.startswith("unix://"):
                sock_path = self.host[len("unix://") :] or self.socket_path
                return UnixSocketHTTPConnection(sock_path, timeout=timeout)
            if self.host.startswith("tcp://"):
                parsed = urllib.parse.urlparse(self.host.replace("tcp://", "http://", 1))
                return http.client.HTTPConnection(parsed.hostname, parsed.port or 2375, timeout=timeout)
            if self.host.startswith("https://"):
                parsed = urllib.parse.urlparse(self.host)
                return http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=timeout)
            if self.host.startswith("http://"):
                parsed = urllib.parse.urlparse(self.host)
                return http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=timeout)
        return UnixSocketHTTPConnection(self.socket_path, timeout=timeout)

    def request(
        self,
        method: str,
        path: str,
        body: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 8.0,
    ) -> Tuple[int, bytes]:
        conn = self._get_connection(timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def ping(self, raise_on_error: bool = False) -> bool:
        try:
            status, data = self.request("GET", "/_ping", timeout=2.0)
            return status == 200 and data.strip() == b"OK"
        except Exception:
            if raise_on_error:
                raise
            return False

    def get_version(self) -> Dict[str, Any]:
        try:
            status, data = self.request("GET", "/version", timeout=3.0)
            if status == 200:
                return json.loads(data.decode("utf-8"))
        except Exception:
            pass
        return {}
