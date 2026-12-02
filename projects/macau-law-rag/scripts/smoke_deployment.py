from __future__ import annotations

import argparse
import json
import os

from macaugov_rag.client import ApiClient, ApiClientError


def main() -> int:
    parser = argparse.ArgumentParser(description="Run safe read-only production smoke checks")
    parser.add_argument("--api-url", default=os.getenv("MACAUGOV_RAG_API_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--api-key", default=None, help="defaults to the first configured server API key")
    args = parser.parse_args()
    api_key = args.api_key or os.getenv("MACAUGOV_RAG_API_KEYS", "").split(",", 1)[0].strip() or None
    client = ApiClient(args.api_url, api_key=api_key, timeout=20)
    try:
        live = client.health()
        ready = client.ready()
        answer = client.query("身份證遺失要怎麼辦", language="zh-hant")
        abstention = client.query("澳门下个月会推出新的旅游补贴吗？", language="zh-hans")
    except ApiClientError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    checks = {
        "liveness": live.get("status") == "ok",
        "readiness": ready.get("status") == "ready",
        "identity_loss_answered": not answer.get("abstained", True),
        "identity_loss_official_child_source": bool(answer.get("citations"))
        and "ps-1065b" in answer["citations"][0]["source_url"],
        "identity_loss_citation_validated": answer.get("citation_validated", False),
        "future_policy_abstained": abstention.get("abstained", False),
    }
    report = {"status": "ok" if all(checks.values()) else "failed", "checks": checks, "documents": ready.get("documents")}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
