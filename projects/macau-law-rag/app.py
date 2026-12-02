from __future__ import annotations

from pathlib import Path

import streamlit as st

from macaugov_rag.config import Settings
from macaugov_rag.offline import OfflineRuntime, build_offline_runtime

PROJECT_ROOT = Path(__file__).resolve().parent


@st.cache_resource(max_entries=2)
def _load_runtime(data_path: str, file_mtime_ns: int, file_size: int) -> OfflineRuntime:
    del file_mtime_ns, file_size
    return build_offline_runtime(PROJECT_ROOT, data_path=data_path)


def _capture_question_for_current_run() -> None:
    st.session_state["pending_question"] = st.session_state.get("question_input", "")
    st.session_state["question_input"] = ""


settings = Settings.from_env(PROJECT_ROOT)
st.set_page_config(
    page_title="澳門法律查詢",
    page_icon=":material/account_balance:",
    layout="wide",
)
st.title("澳門法律查詢")
st.caption("以下為本機官方資料摘錄；各法例現行效力未逐項核實，適用範圍及生效日期請以引用原文為準。")

try:
    corpus_stat = settings.data_path.stat()
    runtime = _load_runtime(
        str(settings.data_path),
        corpus_stat.st_mtime_ns,
        corpus_stat.st_size,
    )
except (OSError, ValueError) as exc:
    st.error(f"無法載入本機語料：{exc}")
    st.stop()

st.caption(f"已收錄官方資料 {len(runtime.documents)} 份 · 資料版本 {runtime.service.corpus_version}")

with st.form("query_form", clear_on_submit=True):
    question = st.text_area(
        "法律問題",
        placeholder="例如：澳門基本法第一條的內容是甚麼？",
        max_chars=settings.max_question_chars,
        height=110,
        key="question_input",
    )
    submitted = st.form_submit_button(
        "查詢",
        type="primary",
        icon=":material/search:",
        on_click=_capture_question_for_current_run,
    )

if submitted:
    question = st.session_state.pop("pending_question", "")
    if not question.strip():
        st.warning("請輸入法律問題。")
    else:
        with st.spinner("正在檢索本機官方資料…"):
            result = runtime.service.answer(question.strip(), language="zh-hant")
        if result.abstained:
            st.info(result.answer, title="暫時無法確認")
        else:
            st.subheader("回答")
            st.write(result.answer)
            st.subheader("官方來源")
            for index, citation in enumerate(result.citations, start=1):
                with st.expander(f"[{index}] {citation.title}", expanded=index == 1):
                    st.caption(citation.department)
                    if citation.section:
                        st.caption(citation.section)
                    if citation.page:
                        st.caption(f"第 {citation.page} 頁")
                    st.link_button(
                        "開啟官方頁面",
                        citation.source_url,
                        icon=":material/open_in_new:",
                    )
                    st.code(citation.snippet, language="text")
