from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ApiClientError(RuntimeError):
    pass


class ApiClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 30,
        client_ip: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.client_ip = client_ip

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict | list:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        if self.client_ip:
            headers["X-Forwarded-For"] = self.client_ip
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read())
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise ApiClientError(f"API HTTP {exc.code}: {detail[:300]}") from exc
        except (URLError, TimeoutError) as exc:
            raise ApiClientError(f"API connection failed: {exc}") from exc

    def health(self) -> dict:
        return self._request("GET", "/api/v1/health")

    def ready(self) -> dict:
        return self._request("GET", "/api/v1/ready")

    def query(self, question: str, language: str, top_k: int = 5) -> dict:
        return self._request(
            "POST",
            "/api/v1/query",
            {"question": question, "language": language, "top_k": top_k},
        )

    def sources(self, language: str | None = None) -> list[dict]:
        suffix = f"?language={language}" if language else ""
        return self._request("GET", f"/api/v1/sources{suffix}")

    def feedback(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/feedback", payload)
