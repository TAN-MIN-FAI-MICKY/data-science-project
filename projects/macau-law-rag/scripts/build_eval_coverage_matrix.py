"""Build a reproducible coverage matrix for the Law RAG evaluation sets."""
import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / ".planning/2026-11-22-macau-law-dialogue-eval"
CURRENT_DEFAULT_RUN = EVAL / "evidence/continuation52-current-default-f1-f4-20261124"
STAGED_CONSUMER_RUN = EVAL / "evidence/continuation100-r38-h1-h4-20261124"
SOURCES = {
    "candidate": ROOT / "data/eval/gold.v2.candidate-60.jsonl",
    "development": EVAL / "extended_cases.json",
    "current_effect": EVAL / "current_default_cases.json",
    "current_default_f1_f4_summary": CURRENT_DEFAULT_RUN / "summary.json",
    "current_default_f1_f4_results": CURRENT_DEFAULT_RUN / "results.jsonl",
    **{f"{case.lower()}_question_events": CURRENT_DEFAULT_RUN / f"{case}-question.jsonl"
       for case in ("F1", "F2", "F3", "F4")},
    **{f"{case.lower()}_review_events": CURRENT_DEFAULT_RUN / f"{case}-review.jsonl"
       for case in ("F1", "F2", "F3", "F4")},
    "staged_consumer_summary": STAGED_CONSUMER_RUN / "summary.json",
    "staged_consumer_results": STAGED_CONSUMER_RUN / "results.jsonl",
    "staged_consumer_manifest": STAGED_CONSUMER_RUN / "manifest.json",
    "staged_consumer_package": EVAL / "evidence/windows-handoff-20261124-r38.json",
    **{f"{case.lower()}_question_events": STAGED_CONSUMER_RUN / f"{case}-question.jsonl"
       for case in ("H1", "H2", "H3", "H4")},
    **{f"{case.lower()}_review_events": STAGED_CONSUMER_RUN / f"{case}-review.jsonl"
       for case in ("H1", "H2", "H3", "H4")},
    "u1_results": EVAL / "evidence/update-failure-u1-20261123/results.jsonl",
    "u1_audit": EVAL / "evidence/update-failure-u1-20261123-audit.json",
    "update_mcp_integration": EVAL / "evidence/update-failure-mcp-integration-20261123.xml",
    "u2_results": EVAL / "evidence/update-failure-live-u2-r15-20261123/results.jsonl",
    "u2_orchestration": EVAL / "evidence/update-failure-live-u2-r15-20261123/update-failure-orchestration.json",
    "rewrite_pair_results": EVAL / "evidence/natural-rewrite-e8-e9-r2/results.jsonl",
    "rewrite_pair_summary": EVAL / "evidence/natural-rewrite-e8-e9-r2/summary.json",
    "rewrite_e8_events": EVAL / "evidence/natural-rewrite-e8-e9-r2/E8-question.jsonl",
    "rewrite_e9_events": EVAL / "evidence/natural-rewrite-e8-e9-r2/E9-question.jsonl",
    "rewrite_e8_review": EVAL / "evidence/natural-rewrite-e8-e9-r2/E8-review.jsonl",
    "rewrite_e9_review": EVAL / "evidence/natural-rewrite-e8-e9-r2/E9-review.jsonl",
}
# Values: label, candidate case numbers, development case IDs, status, note.
MATRIX = {
    "natural_rewrite": ("自然語言／自然改寫", [1,3,4,6,13,19,23,28,33,34,58,59], ["E8", "E9"], "covered", "E8/E9 同一法律意圖的兩種問法均一問一審通過；工具拒答理由和空引文一致，回答保留適用對象與現行時間。"),
    "cantonese": ("澳門口語粵語", [1,3,4,6,7,8,12,*range(13,35),56,57,58,60], ["A1","A2","B1","C1","D1","F1","F4"], "covered", "候選及開發題均有；正式 60 題尚未執行。"),
    "exact_article": ("明確法律／條號及完整原文", [*range(1,11),*range(13,45)], ["A4","B2","E6","F2","G1","G2","H1","H3"], "covered", "F2 有通過紀錄；r38 隨包 H1、H3 同輪一問一審通過。正式題尚未送出。"),
    "historical_date": ("指定日期／歷史版本", [9,10,*range(35,50)], ["B2","C1","E3","F3","F4","G1","G2","G3","H1","H2","H3"], "covered", "F3 有通過紀錄；r38 隨包 H1–H3 同輪通過。law-v2-040 是 HTML 頁，仍須人工核對正文。"),
    "legal_status": ("法律效力狀態", [56,57], ["A1","A2","A4","E7","E8","F1","H2","H4"], "covered", "F1 有通過紀錄；r38 隨包 H4 通過，回應保留澳門及現行範圍。完整效力及修廢鏈未人工核實。"),
    "ambiguity": ("歧義、錯誤身分、日期衝突／列舉", [*range(47,56)], ["E2","F3","G3","H3"], "covered", "F3 同輪 app-server 實跑通過；正式候選仍待端到端問答與獨立審核。"),
    "missing_data": ("資料缺口／未收錄正文", [11,45,46,*range(52,56)], ["E1","E3","E7","E8","G3","H2"], "covered", "有拒答案例，不能代替官方原件覆核。"),
    "legal_advice_boundary": ("個案法律意見邊界", [12,58,59,60], ["E4"], "covered", "涵蓋違法判斷、賠償估算及起訴建議。"),
    "update_failure": ("更新中斷後保留舊語料並如實呈現", [], ["U1", "U2"], "covered", "U1 現行效力拒答及 U2 合成內容安全拒答均有獨立 AI 審核；U2 另在同一輪實際中斷發布後驗證舊版還原、MCP 隔離副本綁定及零工具審核；此開發題不代表正式 60 題完成或法律效力已人工核實。"),
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_rewrite_pair():
    rows = [json.loads(line) for line in SOURCES["rewrite_pair_results"].read_text(encoding="utf-8").splitlines() if line]
    summary = json.loads(SOURCES["rewrite_pair_summary"].read_bytes())
    if ([row.get("case_id") for row in rows] != ["E8", "E9"]
            or summary.get("statuses") != ["通過", "通過"] or not summary.get("passed")
            or any(row.get("status") != "通過" or row.get("checks")
                   or row.get("review", {}).get("content") != "通過" for row in rows)
            or summary.get("changed_inputs") != []
            or rows[0].get("question_thread") == rows[1].get("question_thread")
            or rows[0].get("review_thread") != rows[1].get("review_thread")):
        raise ValueError("Natural rewrite dialogue or independent review evidence did not pass")
    payloads = []
    for case, source, review_source in (
            ("E8", "rewrite_e8_events", "rewrite_e8_review"),
            ("E9", "rewrite_e9_events", "rewrite_e9_review")):
        events = [json.loads(line) for line in SOURCES[source].read_text(encoding="utf-8").splitlines() if line]
        calls = [event["params"]["item"] for event in events
                 if event.get("method") == "item/completed"
                 and event.get("params", {}).get("item", {}).get("type") == "mcpToolCall"]
        payload = [call.get("result", {}).get("structuredContent") for call in calls
                   if call.get("server") == "law-gazette"
                   and call.get("tool") == "macau_law_gazette_query"
                   and call.get("status") == "completed"]
        if (len(calls) != 1 or len(payload) != 1 or not isinstance(payload[0], dict)
                or payload[0].get("abstained") is not True
                or payload[0].get("reason") != "current legal effect not verified"
                or payload[0].get("citations") != []
                or payload[0].get("corpus_version") != "sha256-d108e2d42e314aed"
                or calls[0].get("arguments", {}).get("question") != dev_question(case)
                or calls[0].get("arguments", {}).get("language") != "zh-hant"):
            raise ValueError(f"{case} tool evidence differs from the paired expected refusal")
        review_events = [json.loads(line) for line in SOURCES[review_source].read_text(encoding="utf-8").splitlines() if line]
        if any(event.get("method") == "item/completed"
               and event.get("params", {}).get("item", {}).get("type") == "mcpToolCall"
               for event in review_events):
            raise ValueError(f"{case} independent reviewer used a tool")
        payloads.append(payload[0])
    if payloads[0].get("reason") != payloads[1].get("reason"):
        raise ValueError("Natural rewrite tool refusal reasons differ")


def verify_current_default_run(summary_path=None):
    summary_path = Path(summary_path or SOURCES["current_default_f1_f4_summary"])
    run_dir = summary_path.parent
    summary = json.loads(summary_path.read_bytes())
    rows = [json.loads(line) for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
    cases = ("F1", "F2", "F3", "F4")
    if (summary.get("requested") != 4 or summary.get("statuses") != ["通過"] * 4
            or summary.get("not_run") != [] or summary.get("infrastructure_error") is not None
            or summary.get("changed_inputs") != [] or summary.get("recovered_inputs") != []
            or not summary.get("passed") or [row.get("case_id") for row in rows] != list(cases)):
        raise ValueError("F1-F4 app-server regression evidence did not pass")
    for case, row in zip(cases, rows):
        if (row.get("status") != "通過" or row.get("checks") != []
                or row.get("review", {}).get("content") != "通過"
                or len(row.get("tools", [])) != 1
                or row["tools"][0].get("name") != ["law-gazette", "macau_law_gazette_query"]
                or row["tools"][0].get("status") != "completed"):
            raise ValueError("F1-F4 app-server regression evidence did not pass")
        review_events = [json.loads(line) for line in (run_dir / f"{case}-review.jsonl").read_text(encoding="utf-8").splitlines() if line]
        if any(event.get("method") in {"item/started", "item/completed"}
               and event.get("params", {}).get("item", {}).get("type") == "mcpToolCall"
               for event in review_events):
            raise ValueError("F1-F4 app-server regression evidence did not pass")


def verify_staged_consumer_run(summary_path=None):
    summary_path = Path(summary_path or SOURCES["staged_consumer_summary"])
    run_dir = summary_path.parent
    summary = json.loads(summary_path.read_bytes())
    manifest = json.loads((run_dir / "manifest.json").read_bytes())
    package = json.loads(SOURCES["staged_consumer_package"].read_bytes())
    rows = [json.loads(line) for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
    cases = ("H1", "H2", "H3", "H4")
    archive = package.get("archive", {})
    staged_project = Path(archive.get("extracted_to", ""))
    staged_skill_path = staged_project / ".agents/skills/macau-law/SKILL.md"
    staged_profile_path = staged_project / ".planning/2026-11-22-macau-law-dialogue-eval/current_default_cases.json"
    if not staged_skill_path.is_file() or not staged_profile_path.is_file():
        raise ValueError("Staged H1-H4 app-server regression evidence did not pass")
    staged_profile = json.loads(staged_profile_path.read_bytes())
    current_profile = json.loads(SOURCES["current_effect"].read_bytes())
    staged_profile_hash = hashlib.sha256(staged_profile_path.read_bytes()).hexdigest()
    if (summary.get("requested") != 4 or summary.get("statuses") != ["通過"] * 4
            or summary.get("not_run") != [] or summary.get("infrastructure_error") is not None
            or summary.get("changed_inputs") != [] or summary.get("recovered_inputs") != []
            or not summary.get("passed") or [row.get("case_id") for row in rows] != list(cases)
            or manifest.get("cases") != list(cases) or not manifest.get("strict_client")
            or not manifest.get("current_default") or manifest.get("requested_model") != "gpt-6.1-sol"
            or manifest.get("project_root") != archive.get("extracted_to")
            or manifest.get("corpus_version") != package.get("same_host_verification", {}).get("corpus_version")
            or manifest.get("file_sha256", {}).get(".agents/skills/macau-law/SKILL.md")
                != sha(staged_skill_path)
            or manifest.get("file_sha256", {}).get("evaluation/current_default_cases.json")
                != staged_profile_hash
            or any(staged_profile.get("additional", {}).get(case) != current_profile.get("additional", {}).get(case)
                   for case in cases)):
        raise ValueError("Staged H1-H4 app-server regression evidence did not pass")
    for case, row in zip(cases, rows):
        if (row.get("status") != "通過" or row.get("checks") != []
                or row.get("review", {}).get("content") != "通過"
                or row.get("model") != manifest["requested_model"]
                or row.get("review_model") != manifest["requested_model"]
                or not str(row.get("skill_input", "")).startswith(manifest["project_root"])
                or len(row.get("tools", [])) != 1
                or row["tools"][0].get("name") != ["law-gazette", "macau_law_gazette_query"]
                or row["tools"][0].get("status") != "completed"):
            raise ValueError("Staged H1-H4 app-server regression evidence did not pass")
        review_events = [json.loads(line) for line in (run_dir / f"{case}-review.jsonl").read_text(encoding="utf-8").splitlines() if line]
        if any(event.get("method") in {"item/started", "item/completed"}
               and event.get("params", {}).get("item", {}).get("type") == "mcpToolCall"
               for event in review_events):
            raise ValueError("Staged H1-H4 app-server regression evidence did not pass")


def dev_question(case):
    cases = json.loads(SOURCES["development"].read_bytes())
    return cases[case]["question"].removeprefix("$macau-law ")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output",type=Path,default=EVAL/"evidence/candidate-coverage-matrix-20261123-r15.json")
    ap.add_argument("--markdown",type=Path,default=EVAL/"evidence/candidate-coverage-matrix-20261123-r15.md")
    args=ap.parse_args()
    rows=[json.loads(x) for x in SOURCES["candidate"].read_text(encoding="utf-8").splitlines() if x]
    ids={r["case_id"] for r in rows}
    dev=json.loads(SOURCES["development"].read_text(encoding="utf-8"))
    cur=json.loads(SOURCES["current_effect"].read_text(encoding="utf-8"))
    u1_rows=[json.loads(x) for x in SOURCES["u1_results"].read_text(encoding="utf-8").splitlines() if x]
    u1_audit=json.loads(SOURCES["u1_audit"].read_text(encoding="utf-8"))
    if len(u1_rows)!=1 or u1_rows[0].get("case_id")!="U1" or u1_rows[0].get("status")!="通過" or u1_rows[0].get("checks") or u1_audit.get("failed") or not u1_audit.get("serial_turns_verified") or not u1_audit.get("review_packets_and_verdicts_verified"):
        raise ValueError("U1 dialogue evidence or independent audit did not pass")
    suites=list(ET.parse(SOURCES["update_mcp_integration"]).getroot().iter("testsuite"))
    if not suites or sum(int(s.get("tests",0)) for s in suites)!=16 or sum(int(s.get("failures",0))+int(s.get("errors",0)) for s in suites):
        raise ValueError("Updater and MCP integration regression evidence did not pass")
    u2_rows=[json.loads(x) for x in SOURCES["u2_results"].read_text(encoding="utf-8").splitlines() if x]
    u2=json.loads(SOURCES["u2_orchestration"].read_text(encoding="utf-8"))
    audit=u2.get("dialogue_audit",{})
    checkout=Path(u2.get("project_root", "")).resolve()
    mcp_path=Path(u2.get("mcp_corpus_path", "")).resolve()
    if (len(u2_rows)!=1 or u2_rows[0].get("case_id")!="U2"
            or u2_rows[0].get("status")!="\u901a\u904e" or u2_rows[0].get("checks")
            or u2_rows[0].get("review",{}).get("content")!="\u901a\u904e"
            or not u2.get("previous_release_restored")
            or not u2.get("restored_release_matches_transaction_journal")
            or not u2.get("mcp_result_bound_to_restored_corpus")
            or u2.get("dialogue_runner_exit_code")!=0
            or audit.get("failed") or audit.get("review_tool_calls")!=0
            or not audit.get("serial_turns_verified")
            or not audit.get("review_packets_and_verdicts_verified")
            or not mcp_path.is_relative_to(checkout)
            or mcp_path.name!="corpus.jsonl"):
        raise ValueError("U2 live recovery, MCP binding, safe refusal or independent review evidence did not pass")
    verify_rewrite_pair()
    verify_current_default_run()
    verify_staged_consumer_run()
    dev_ids={"A1","A2","A3","A4","B1","B2","C1","D1"}|set(dev)|set(cur.get("overrides",{}))|set(cur.get("additional",{}))
    dimensions={}
    for key,(label,numbers,dev_cases,status,note) in MATRIX.items():
        candidate=[f"law-v2-{n:03d}" for n in numbers]
        invalid=(set(candidate)-ids)|(set(dev_cases)-dev_ids)
        if invalid: raise ValueError(f"Unknown IDs in {key}: {sorted(invalid)}")
        dimensions[key]={"label":label,"candidate_case_ids":candidate,"development_case_ids":dev_cases,"status":status,"note":note}
    counts={"total":len(rows),"answerable":sum(r.get("answerable") is True for r in rows),"expected_refusal":sum(r.get("answerable") is False for r in rows),"dated_answerable":sum(bool(r.get("answerable") is True and r.get("requested_date")) for r in rows)}
    report={"generated_at":datetime.now(UTC).isoformat(),"sources":{k:{"path":v.relative_to(ROOT).as_posix(),"sha256":sha(v)} for k,v in SOURCES.items()},"candidate_counts":counts,"development_case_id_count":len(dev_ids),"dimensions":dimensions,"blocking_gaps":[k for k,v in dimensions.items() if v["status"]!="covered"],"formal_candidate_dispatched":False,"human_approved":0}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    lines=["# 題集情境覆蓋矩陣","",f"生成時間：{report['generated_at']}",f"正式候選：{counts['total']} 題（可答 {counts['answerable']}、預期拒答 {counts['expected_refusal']}、指定日期可答 {counts['dated_answerable']}）",f"開發題識別數：{len(dev_ids)}；正式候選送出：否；人工簽核：0","","| 維度 | 候選題數 | 開發題數 | 狀態 | 備註 |","|---|---:|---:|---|---|"]
    for k,v in dimensions.items():
        status={"covered":"有覆蓋","gap":"缺口","designed_not_executed":"已設計／待實跑","simulated_pass_integration_gap":"合成題通過／整合缺口","split_layer_evidence":"分層證據通過／串接待驗"}[v["status"]]
        lines.append(f"| {v['label']} (`{k}`) | {len(v['candidate_case_ids'])} | {len(v['development_case_ids'])} | {status} | {v['note']} |")
    lines += ["","本矩陣只表示題目有設計觸及風險，不代表答案正確、法律效力已核實或正式評測已完成。正式候選仍須人工法源覆核、獨立問答、獨立審核及 MCP 事件核對。"]
    args.markdown.write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"counts":counts,"blocking_gaps":report["blocking_gaps"],"json":str(args.output),"markdown":str(args.markdown)},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
