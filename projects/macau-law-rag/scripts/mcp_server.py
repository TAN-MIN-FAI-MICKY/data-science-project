"""Independent stdio MCP server for law-gazette."""
from __future__ import annotations

import json
import logging
import os
import sys
import traceback
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
from macaugov_rag.config import Settings
from macaugov_rag.law_release import release_access
from macaugov_rag.models import SourceSummary
from macaugov_rag.offline import build_offline_runtime
from macaugov_rag.service import QaService

PROJECT_ID = 'law-gazette'
QUERY_TOOL = 'macau_law_gazette_query'
SOURCES_TOOL = 'macau_law_gazette_sources'
PROTOCOL_VERSION = "2025-06-18"
LOGGER = logging.getLogger(PROJECT_ID + ".mcp")


class RPCArgumentError(ValueError):
    """Public validation errors use fixed text and never contain query contents."""


def _add_version_evidence_text(citation: dict[str, Any]) -> None:
    if not citation["version_verified_through"]:
        return
    end = citation["effective_until"] or "未核實"
    lines = [
        f'版本起始日：{citation["effective_from"] or "未核實"}',
        f"終止日：{end}（有日期時不含當日）",
        f'版本已核對至：{citation["version_verified_through"]}',
        "版本證據網址：",
        *(citation["version_evidence_urls"] or ["未核實"]),
        *citation["version_applicability_notes"],
    ]
    citation["version_evidence_text"] = "\n".join(lines)


def write_message(payload: dict[str, Any]) -> None:
    sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()

def error(request_id: Any, message: str, code: int = -32000) -> None:
    write_message({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}})

def build_local() -> tuple[QaService, list]:
    runtime = build_offline_runtime(PROJECT_ROOT)
    return runtime.service, runtime.documents

class Server:
    def __init__(self) -> None:
        self.settings = Settings.from_env(PROJECT_ROOT)
        self._loaded_state = self._data_state()
        self.service, self.documents = build_local()

    def _data_state(self) -> tuple:
        paths = (self.settings.data_path, self.settings.manifest_path,
                 PROJECT_ROOT / "data/models/ready.json")
        with release_access(PROJECT_ROOT):
            return tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size)
                         if path and path.is_file() else (str(path), None, None) for path in paths)

    def _refresh_if_changed(self) -> None:
        observed = self._data_state()
        if observed != self._loaded_state:
            service, documents = build_local()
            self.service, self.documents = service, documents
            self._loaded_state = observed
    @staticmethod
    def tools() -> list[dict[str, Any]]:
        definitions = [
            {"name": QUERY_TOOL, "title": '查詢澳門法律', "description": "只檢索本專案官方語料。使用者可用自然語言或不同說法提問，不要求固定句式；先照原意查詢。若拒答或引文不能直接回答問題，將同一問題改寫為核心法律概念、法名或條號，再呼叫本工具查證；可再試一種改寫。只使用直接支持答案的引文，否則拒答，不得把其他法律提及該法的段落冒充本文。引文須原樣回報 legal_status；unknown 表示效力未核實，不可推斷為現行有效。不得改用外部工具搜尋法律。", "inputSchema": {"type":"object","properties":{"question":{"type":"string"},"language":{"type":"string","enum":["zh-hant","zh-hans","en"]},"top_k":{"type":"integer","minimum":1,"maximum":10}},"required":["question"]}},
            {"name": SOURCES_TOOL, "title": 'List Macau law and gazette sources', "description": "List only sources from this isolated project corpus.", "inputSchema": {"type":"object","properties":{"language":{"type":"string","enum":["zh-hant","zh-hans","en"]},"limit":{"type":"integer","minimum":1,"maximum":100}}}},
        ]
        for definition in definitions:
            definition["annotations"] = {
                "readOnlyHint": True, "destructiveHint": False,
                "idempotentHint": True, "openWorldHint": False,
            }
            if definition["name"] == QUERY_TOOL:
                definition["description"] += (
                    "如果工具明示已找到官方來源但沒有可檢索正文，這是確認的語料缺口，直接說明資料不足即可。"
                    "來源清單不會補出缺失正文，不要再藉清單推斷法律內容。"
                    "問題含年份、日期或歷史時間時，任何改寫均須保留該時間，不能刪掉日期再拿最新版本代答。"
                    "相對時間可直接傳原句；若轉換成具體日期，問題只放目標日期，不要再附另一個基準日期或時鐘說明。"
                    "query_period_start/end 表示查詢期間；effective_until 為不含終止日。"
                    "須一併說明引文的版本起訖、version_applicability_notes 時間適用條件及版本證據；文字版本已核對不代表法律效力已專業審核。"
                    "各段時間適用條件附有本段官方來源，必須用該段的確切網址，不可用母法或其他證據網址代替。"
                    "回傳引用包含 version_evidence_text 時，完整照錄該欄作版本資料，即使是同一話題的追問；勿自行縮寫或遺漏條件。"
                    "每次作答或拒答均照錄查詢回傳的 data_times_text。"
                )
            else:
                definition["description"] = (
                    "列出本專案已收錄來源的資料摘要，不提供法條正文。limit 只接受 1 至 100，"
                    "total_count 表示全部來源數；不能把 limit 設成 total_count 或超出 100。"
                    "對於 query 已確認沒有可檢索正文的法律，應依資料不足拒答，無須再列來源清單。"
                )
        return definitions
    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self._refresh_if_changed()
        if name == QUERY_TOOL:
            question=args.get("question")
            if not isinstance(question,str) or not question.strip(): raise RPCArgumentError("question must be a non-empty string")
            language=args.get("language")
            if language is not None and language not in {"zh-hant","zh-hans","en"}: raise RPCArgumentError("invalid language")
            top_k=args.get("top_k",5)
            if not isinstance(top_k,int) or isinstance(top_k,bool) or not 1 <= top_k <= 10: raise RPCArgumentError("top_k must be 1..10")
            result=self.service.answer(question,language=language,top_k=top_k).model_dump(mode="json")
            for citation in result["citations"]:
                _add_version_evidence_text(citation)
            settings = Settings.from_env(PROJECT_ROOT)
            result["project_id"] = settings.project_id
            result["corpus_version"] = result.get("corpus_version", "unknown")
            result["data_times_text"] = "\n".join([
                f'來源最後檢查時間：{result.get("source_checked_at") or "未核實"}',
                f'法律內容最後變更時間：{result.get("legal_content_last_changed_at") or "未核實"}',
                f'語料版本：{result["corpus_version"]}',
            ])
            result["corpus_path"] = str(settings.data_path)
            result["engine_version"] = "article-versions-v2"
            return result
        if name == SOURCES_TOOL:
            language=args.get("language")
            limit=args.get("limit",30)
            if language is not None and language not in {"zh-hant","zh-hans","en"}: raise RPCArgumentError("invalid language")
            if not isinstance(limit,int) or isinstance(limit,bool) or not 1 <= limit <= 100: raise RPCArgumentError("limit must be 1..100")
            rows = [
                SourceSummary(
                    document_id=d.document_id,
                    title=d.title,
                    department=d.department,
                    language=d.language,
                    document_type=d.document_type,
                    source_url=d.source_url,
                    published_date=d.published_date,
                    effective_date=d.effective_date,
                    last_updated=d.last_updated,
                    version=d.version,
                    status=d.status,
                    status_evidence=d.status_evidence,
                    retrieval_eligible=d.retrieval_eligible,
                ).model_dump(mode="json")
                for d in self.documents
                if language is None or d.language == language
            ]
            return {
                "project_id": self.settings.project_id,
                "corpus_version": self.service.corpus_version,
                "sources": rows[:limit],
                "total_count": len(rows),
                "truncated": len(rows) > limit,
            }
        raise RPCArgumentError("unknown tool")

def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=os.getenv("MCP_LOG_LEVEL","WARNING"))
    server=None
    for raw in sys.stdin.buffer:
        if not raw.strip(): continue
        req=None
        try:
            req=json.loads(raw.decode("utf-8")); method=req.get("method"); rid=req.get("id")
            if method == "initialize":
                write_message({"jsonrpc":"2.0","id":rid,"result":{"protocolVersion":PROTOCOL_VERSION,"capabilities":{"tools":{}},"serverInfo":{"name":PROJECT_ID,"version":"0.1.0"}}})
            elif method in {"notifications/initialized","notifications/cancelled"}: continue
            elif method == "ping": write_message({"jsonrpc":"2.0","id":rid,"result":{}})
            elif method == "tools/list":
                write_message({"jsonrpc":"2.0","id":rid,"result":{"tools":Server.tools()}})
            elif method == "tools/call":
                server=server or Server(); params=req.get("params") or {}; result=server.call(params.get("name",""),params.get("arguments") or {}); write_message({"jsonrpc":"2.0","id":rid,"result":{"structuredContent":result,"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}})
            else: error(rid, "method not found", -32601)
        except json.JSONDecodeError:
            error(req.get("id") if isinstance(req, dict) else None, "invalid JSON", -32700)
        except RPCArgumentError as exc:
            error(req.get("id") if isinstance(req, dict) else None, str(exc), -32602)
        except Exception as exc:  # noqa: BLE001 - sanitize all failures at the private-query RPC boundary
            # Exception messages and tracebacks may contain the private query.
            LOGGER.error("MCP request failed (%s)", type(exc).__name__)
            os_code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
            diagnostic = f"{type(exc).__name__}; os_code={os_code}" if isinstance(os_code, int) else type(exc).__name__
            frames = traceback.extract_tb(exc.__traceback__)
            if frames:
                origin = frames[-1]
                diagnostic += f"; site={Path(origin.filename).name}:{origin.lineno}:{origin.name}"
            error(req.get("id") if isinstance(req, dict) else None,
                  f"internal error ({diagnostic})", -32603)

if __name__ == "__main__": main()
