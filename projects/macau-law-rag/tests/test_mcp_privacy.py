"""The MCP error boundary must not disclose query text in diagnostic output."""
from __future__ import annotations

import importlib.util
import io
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("failure_class", [RuntimeError, ValueError, OSError])
def test_unexpected_mcp_error_does_not_log_or_echo_question(monkeypatch, caplog, failure_class) -> None:
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("law_mcp_privacy", root / "scripts/mcp_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    private_question = "私人測試問題_不應出現在錯誤日誌_72941"

    def failing_call(name, arguments):
        if failure_class is OSError:
            raise OSError(13, arguments["question"])
        raise failure_class(arguments["question"])

    # Only replace the expensive query operation; exercise the real RPC/error boundary.
    monkeypatch.setattr(module, "Server", lambda: SimpleNamespace(call=failing_call))
    request = {"jsonrpc": "2.0", "id": 37, "method": "tools/call", "params": {
        "name": "macau_law_gazette_query", "arguments": {"question": private_question},
    }}
    stdin = io.TextIOWrapper(io.BytesIO((json.dumps(request) + "\n").encode()), encoding="utf-8")
    output = io.BytesIO()
    stdout = io.TextIOWrapper(output, encoding="utf-8")
    monkeypatch.setattr(module.sys, "stdin", stdin)
    monkeypatch.setattr(module.sys, "stdout", stdout)
    with caplog.at_level(logging.ERROR, logger="law-gazette.mcp"):
        module.main()
    stdout.flush()
    response = json.loads(output.getvalue())

    assert private_question not in caplog.text
    assert private_question not in json.dumps(response, ensure_ascii=False)
    assert ("PermissionError" if failure_class is OSError else failure_class.__name__) in caplog.text
    assert response["id"] == 37
    assert response["error"]["code"] == -32603
    if failure_class is OSError:
        assert "os_code=13" in response["error"]["message"]
