"""Streamlit 前端（用户交互层）。

两种运行方式：
1. 前后端分离（默认）：streamlit run ui/main.py，并启动 uvicorn app.api:app --port 8000
2. 本地直连模式（云端部署用）：设置环境变量 LOCAL_MODE=1，或在检测不到后端时自动启用

交互能力：
- 双模式组卷：「一句话智能组卷」（自然语言解析）/「精确配置组卷」
- 学习阶段：初学 / 复习 / 深入，一键联动难度分布与题型侧重
- 单元级细选、难度分布微调、多套 A/B 对比生成
- 试卷质量雷达图、难度拟合对比、知识点覆盖进度、AI 智能点评
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import requests
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

API = os.getenv("API_BASE", "http://127.0.0.1:8000")

st.set_page_config(page_title="小学数学自动组卷系统", page_icon="📐", layout="wide")


@st.cache_data(ttl=600, show_spinner=False)
def backend_alive() -> bool:
    try:
        return requests.get(f"{API}/api/health", timeout=1.5).status_code == 200
    except Exception:  # noqa: BLE001
        return False


LOCAL = os.getenv("LOCAL_MODE", "").lower() in ("1", "true", "yes") or not backend_alive()

if LOCAL:
    from app import db as _db, local_api

    _db.init_db()

CSS = """
<style>
    .block-container {padding-top: 2rem;}
    .paper-title {text-align:center; font-size:26px; font-weight:700; margin-bottom:4px;}
    .paper-sub {text-align:center; color:#666; margin-bottom:18px;}
    .q-stem {font-size:16px; line-height:1.9; margin-bottom:6px;}
    .q-opt {font-size:15px; color:#333; padding-left:22px; line-height:1.9;}
    .tag {display:inline-block; padding:1px 8px; border-radius:10px; font-size:12px;
          background:#eef3ff; color:#3355aa; margin-right:6px;}
    .tag-warn {background:#fff3e0; color:#a15c00;}
    .tag-ok {background:#e8f5e9; color:#2e7d32;}
    .stage-card {padding:12px 14px; border-radius:10px; border:1px solid #e3e8ef;
                 background:#fafbfd; margin-bottom:10px;}
    .score-ring {font-size:40px; font-weight:800; text-align:center; line-height:1;}
    .cov-bar {height:10px; border-radius:5px; background:#eee; overflow:hidden; margin:3px 0;}
    .cov-fill {height:100%; background:linear-gradient(90deg,#5b8def,#34c38f);}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# ------------------------------- 基础请求 -------------------------------
def api_get(path: str, **params):
    if LOCAL:
        try:
            return local_api.get(path, params)
        except Exception as exc:  # noqa: BLE001
            st.error(f"本地模式调用失败：{exc}")
            return None
    try:
        r = requests.get(f"{API}{path}", params=params, timeout=60)
        r.raise_for_status()
        return r.json()
    except Exception as exc:  # noqa: BLE001
        st.error(f"接口调用失败：{exc}\n请确认后端已启动：uvicorn app.api:app --port 8000")
        return None


def api_post(path: str, payload: dict, timeout=1200):
    if LOCAL:
        try:
            return local_api.post(path, payload)
        except ValueError as exc:
            st.error(f"请求失败：{exc}")
            return None
        except Exception as exc:  # noqa: BLE001
            st.error(f"本地模式调用失败：{exc}")
            return None
    try:
        r = requests.post(f"{API}{path}", json=payload, timeout=timeout)
        if r.status_code >= 400:
            st.error(f"请求失败（{r.status_code}）：{r.json().get('detail', r.text)}")
            return None
        return r.json()
    except Exception as exc:  # noqa: BLE001
        st.error(f"接口调用失败：{exc}")
        return None


def api_delete(path: str):
    if LOCAL:
        try:
            return local_api.delete(path)
        except Exception:  # noqa: BLE001
            return False
    try:
        requests.delete(f"{API}{path}", timeout=30)
        return True
    except Exception:  # noqa: BLE001
        return False


def fetch_file(pid: int, fmt: str) -> bytes | None:
    try:
        if LOCAL:
            return local_api.download(pid, fmt)
        r = requests.get(f"{API}/api/papers/{pid}/download", params={"fmt": fmt}, timeout=120)
        return r.content if r.status_code == 200 else None
    except Exception:  # noqa: BLE001
        return None


@st.cache_data(ttl=300)
def load_meta():
    return api_get("/api/meta")


@st.cache_data(ttl=120)
def load_knowledge(grade: int, semester: int):
    return api_get("/api/knowledge", grade=grade, semester=semester)


@st.cache_data(ttl=120)
def load_units(grade: int, semester: int):
    return api_get("/api/units", grade=grade, semester=semester) or []


# ------------------------------- 可视化组件 -------------------------------
def radar_svg(values: list[float], labels: list[str], size: int = 260) -> str:
    """手绘 SVG 雷达图（零依赖），values 为 0-100。"""
    n = len(values)
    cx, cy, r = size / 2, size / 2, size / 2 - 36
    angles = [math.pi * 2 * i / n - math.pi / 2 for i in range(n)]

    def pt(ang, radius):
        return cx + radius * math.cos(ang), cy + radius * math.sin(ang)

    # 网格（5 层）
    grid = ""
    for layer in range(1, 6):
        rr = r * layer / 5
        pts = " ".join(f"{pt(a, rr)[0]:.1f},{pt(a, rr)[1]:.1f}" for a in angles)
        grid += f'<polygon points="{pts}" fill="none" stroke="#e3e8ef" stroke-width="1"/>'
    # 轴线
    axes = ""
    for a in angles:
        x, y = pt(a, r)
        axes += f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="#e3e8ef"/>'
    # 数据多边形
    dpts = []
    for v, a in zip(values, angles):
        x, y = pt(a, r * max(0, min(100, v)) / 100)
        dpts.append((x, y))
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in dpts)
    dots = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="#5b8def"/>' for x, y in dpts)
    # 标签
    labels_svg = ""
    for lab, a in zip(labels, angles):
        x, y = pt(a, r + 18)
        anchor = "middle"
        labels_svg += (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" '
                       f'font-size="12" fill="#444">{lab}</text>')
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}">'
            f'{grid}{axes}'
            f'<polygon points="{poly}" fill="rgba(91,141,239,0.25)" '
            f'stroke="#5b8def" stroke-width="2"/>{dots}{labels_svg}</svg>')


def quality_radar(m: dict) -> None:
    actual = m.get("difficulty_ratio") or {}
    target = m.get("target_ratio") or {}
    diff_fit = max(0, 100 - sum(abs(actual.get(d, 0) - target.get(d, 0)) for d in target) * 120)
    vals = [
        round(m.get("coverage", 0) * 100, 1),
        round(diff_fit, 1),
        round(m.get("avg_quality", 0), 1),
        round(m.get("pass_rate", 0), 1),
        round(m.get("fitness", 0) * 100, 1),
    ]
    labs = ["知识点覆盖", "难度拟合", "题目质量", "校验通过", "综合适应度"]
    st.markdown(f"<div style='text-align:center'>{radar_svg(vals, labs)}</div>",
                unsafe_allow_html=True)


def difficulty_compare(m: dict) -> None:
    import pandas as pd
    actual = m.get("difficulty_ratio") or {}
    target = m.get("target_ratio") or {}
    if not target:
        return
    df = pd.DataFrame({
        "难度": list(target.keys()),
        "目标占比": [round(target.get(d, 0) * 100, 1) for d in target],
        "实际占比": [round(actual.get(d, 0) * 100, 1) for d in target],
    }).set_index("难度")
    st.bar_chart(df, height=200)


def coverage_bar(paper: dict) -> None:
    items = paper.get("items") or []
    total_codes = paper.get("metrics", {}).get("slots") or len(items) or 1
    used = {q.get("knowledge_code") for q in items if q.get("knowledge_code")}
    # 目标知识点数：从 metrics 推断
    target_n = len(used)  # 占位
    m = paper.get("metrics") or {}
    cov = m.get("coverage", 0)
    pct = round(cov * 100, 1)
    st.markdown(f"知识点覆盖：<b>{pct}%</b>", unsafe_allow_html=True)
    st.markdown(
        f"<div class='cov-bar'><div class='cov-fill' style='width:{pct}%'></div></div>",
        unsafe_allow_html=True)
    used_names = m.get("knowledge_used") or []
    if used_names:
        st.caption("已考查知识点（" + str(len(used_names)) + "）：" + "、".join(used_names[:12])
                   + ("…" if len(used_names) > 12 else ""))


# ------------------------------- 题目/试卷渲染 -------------------------------
def render_question(q: dict, no: int, show_answer: bool = True):
    tags = (f"<span class='tag'>{q.get('knowledge_name','')}</span>"
            f"<span class='tag'>{q.get('difficulty','')}</span>")
    quality = q.get("quality", 0)
    tags += f"<span class='tag {'tag-ok' if quality >= 80 else 'tag-warn'}'>质量 {quality}</span>"
    st.markdown(f"<div class='q-stem'><b>{no}.</b> {q['stem']} {tags}</div>", unsafe_allow_html=True)
    if q.get("options"):
        cols = st.columns(2)
        for i, o in enumerate(q["options"]):
            cols[i % 2].markdown(f"<div class='q-opt'>{o}</div>", unsafe_allow_html=True)
    if show_answer:
        with st.expander("答案与解析"):
            st.write(f"**答案：** {q['answer']}")
            st.write(f"**解析：** {q.get('analysis') or '略'}")
            if q.get("checks"):
                for c in q["checks"]:
                    flag = "✅" if c.get("skipped") or c.get("passed") else "❌"
                    st.caption(f"{flag} {c['name']}：{c.get('detail','')}")


def render_quality_card(m: dict):
    review = m.get("review") or {}
    score = review.get("score", 0)
    grade = review.get("grade", "—")
    color = {"优秀": "#2e7d32", "良好": "#5b8def", "合格": "#a15c00"}.get(grade, "#c62828")
    c1, c2 = st.columns([1, 2])
    c1.markdown(
        f"<div class='score-ring' style='color:{color}'>{score}</div>"
        f"<div style='text-align:center;color:{color};font-weight:600'>{grade}</div>",
        unsafe_allow_html=True)
    c2.markdown("**试卷智能点评**")
    for h in review.get("highlights", []):
        c2.markdown(f"- ✅ {h}")
    for it in review.get("issues", []):
        c2.markdown(f"- ⚠️ {it}")
    for ad in review.get("advice", []):
        c2.markdown(f"- 💡 {ad}")


def render_paper(paper: dict, show_metrics: bool = True, compact: bool = False):
    m = paper.get("metrics") or {}
    st.markdown(f"<div class='paper-title'>{paper.get('title','')}</div>", unsafe_allow_html=True)
    st.markdown(
        f"<div class='paper-sub'>时间：{paper.get('duration',60)} 分钟　满分："
        f"{int(float(paper.get('total_score') or 0))} 分　共 {len(paper.get('items', []))} 题"
        f"{'　·　' + (m.get('stage','')) if m.get('stage') else ''}</div>",
        unsafe_allow_html=True)

    if show_metrics and m:
        if m.get("review"):
            render_quality_card(m)
            st.divider()
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("生成耗时", f"{m.get('elapsed', 0)} s")
        k2.metric("校验通过率", f"{m.get('pass_rate', 0)} %")
        k3.metric("知识点覆盖率", f"{round(m.get('coverage', 0) * 100, 1)} %")
        k4.metric("平均质量分", m.get("avg_quality", 0))
        k5.metric("综合适应度", m.get("fitness", 0))
        cL, cR = st.columns(2)
        with cL:
            st.caption("试卷质量雷达图")
            quality_radar(m)
        with cR:
            st.caption("难度分布：目标 vs 实际（%）")
            difficulty_compare(m)
            st.caption("知识点覆盖")
            coverage_bar(paper)
        if m.get("fitness_history") and not compact:
            st.caption("遗传算法适应度收敛曲线")
            st.line_chart({"适应度": m["fitness_history"]}, height=140)
        if not compact:
            with st.expander("本次组卷过程指标", expanded=False):
                st.write(f"候选题 {m.get('candidates')} 道，通过校验 {m.get('passed')} 道，"
                         f"补题 {len(m.get('fill_log', []))} 次")
                st.write(f"难度分布：{m.get('difficulty_ratio')}　目标：{m.get('target_ratio')}")
                if m.get("reject_samples"):
                    st.caption("典型未通过原因：")
                    for r in m["reject_samples"]:
                        st.caption(f"- {r}")

    tabs = st.tabs(list(paper.get("sections", {}).keys()) or ["题目"])
    for tab, (qtype, qs) in zip(tabs, paper.get("sections", {}).items()):
        with tab:
            for i, q in enumerate(qs, 1):
                render_question(q, i)


def export_buttons(paper: dict):
    c1, c2 = st.columns(2)
    docx = fetch_file(paper["id"], "docx")
    c1.download_button("⬇️ 导出 Word", docx or b"", file_name=f"{paper.get('title','试卷')}.docx",
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       use_container_width=True, disabled=not docx)
    pdf = fetch_file(paper["id"], "pdf")
    c2.download_button("⬇️ 导出 PDF", pdf or b"", file_name=f"{paper.get('title','试卷')}.pdf",
                       mime="application/pdf", use_container_width=True, disabled=not pdf)


# ------------------------------- 阶段联动 -------------------------------
def stage_counts(stage_cfg: dict, total: int | None = None) -> dict:
    """按阶段题型侧重系数分配题量。"""
    from app.constants import DEFAULT_BLUEPRINT, QUESTION_TYPES
    bias = stage_cfg.get("type_bias") or {t: 1.0 for t in QUESTION_TYPES}
    if total is None:
        total = sum(DEFAULT_BLUEPRINT[t]["count"] for t in QUESTION_TYPES)
    weights = {t: max(0.1, bias.get(t, 1.0)) * DEFAULT_BLUEPRINT[t]["count"]
               for t in QUESTION_TYPES}
    wsum = sum(weights.values()) or 1
    raw = {t: total * weights[t] / wsum for t in QUESTION_TYPES}
    counts = {t: int(raw[t]) for t in QUESTION_TYPES}
    rem = total - sum(counts.values())
    order = sorted(QUESTION_TYPES, key=lambda t: raw[t] - counts[t], reverse=True)
    for i in range(max(0, rem)):
        counts[order[i % len(order)]] += 1
    return {t: max(0, counts[t]) for t in QUESTION_TYPES}


def apply_stage_to_state(stage: str, meta: dict):
    """把阶段配置写入 session_state，驱动难度滑块与题量输入刷新。"""
    cfg = (meta.get("stages") or {}).get(stage) or {}
    ratio = cfg.get("ratio") or {}
    st.session_state["wb_d1"] = float(ratio.get("基础", 0.5))
    st.session_state["wb_d2"] = float(ratio.get("中等", 0.35))
    total = sum(st.session_state.get(f"cnt_{t}", 5) for t in meta["question_types"])
    counts = stage_counts(cfg, total)
    for t in meta["question_types"]:
        st.session_state[f"cnt_{t}"] = counts.get(t, 0)
    st.session_state["wb_stage"] = stage


# ------------------------------- 组卷工作台 -------------------------------
def _collect_form_payload(meta: dict, grade: int, semester: int, title: str,
                          duration: int, picked_units: list, picked_codes: list,
                          counts: dict, score_cfg: dict, provider: str, verify: bool,
                          pop_size: int, generations: int, extra: float, stage: str) -> dict:
    d1 = st.session_state.get("wb_d1", 0.5)
    d2 = st.session_state.get("wb_d2", 0.35)
    d3 = max(0.0, round(1 - d1 - d2, 2))
    return {
        "title": title, "grade": grade, "semester": semester,
        "units": picked_units, "knowledge_codes": picked_codes,
        "type_counts": counts, "type_scores": score_cfg,
        "difficulty_ratio": {"基础": d1, "中等": d2, "提升": d3},
        "duration": duration, "provider": provider, "verify": verify,
        "extra_ratio": extra, "pop_size": pop_size, "generations": generations,
        "stage": stage,
    }


def page_workbench():
    meta = load_meta()
    if not meta:
        return
    stages = meta.get("stages") or {}

    st.subheader("📝 组卷工作台")
    mode = st.radio("选择组卷方式", ["一句话智能组卷", "精确配置组卷"],
                    horizontal=True, label_visibility="collapsed",
                    key="wb_mode")

    if mode == "一句话智能组卷":
        _page_intent(meta, stages)
    else:
        _page_form(meta, stages)

    # 结果展示（两种模式共用 session_state）
    batch = st.session_state.get("batch_result")
    paper = st.session_state.get("paper")
    if batch:
        _render_batch_result(batch)
    elif paper:
        st.divider()
        export_buttons(paper)
        render_paper(paper)
        if st.button("清空预览", use_container_width=True):
            st.session_state.pop("paper", None)
            st.rerun()


def _page_intent(meta: dict, stages: dict):
    st.markdown("**💬 用一句话描述你的组卷需求，AI 自动解析为组卷参数**")
    examples = [
        "五年级上册，小数乘法单元，复习用，侧重应用题，难度中等偏上",
        "三年级下册，面积，初学，简单点，20道题",
        "六年级上册，圆这个单元，深入拓展，多来点应用题和计算题",
    ]
    cols = st.columns(len(examples))
    for c, ex in zip(cols, examples):
        if c.button(ex, use_container_width=True, key=f"ex_{ex[:6]}"):
            st.session_state["intent_text"] = ex
    text = st.text_area("需求描述", height=90, key="intent_text",
                        placeholder="例如：五年级上册，小数乘法单元，复习用，侧重应用题…")

    if st.button("🔍 解析需求", type="primary", use_container_width=True):
        with st.spinner("正在解析需求…"):
            res = api_post("/api/papers/parse-intent", {"text": text, "provider": "mock"})
        if res:
            st.session_state["parsed"] = res
            st.success("解析完成，下方可查看并生成；也可点「转入精确模式微调」")

    parsed = st.session_state.get("parsed")
    if parsed:
        p = parsed["payload"]
        st.markdown("<div class='stage-card'><b>解析结果</b>", unsafe_allow_html=True)
        for e in parsed.get("explain", []):
            st.markdown(f"- {e}")
        c1, c2, c3, c4 = st.columns(4)
        c1.write(f"**年级学期**：{p['grade']} 年级 {'上册' if p['semester']==1 else '下册'}")
        c2.write(f"**学习阶段**：{p.get('stage','—')}")
        c3.write(f"**单元范围**：{'、'.join(p['units']) if p['units'] else '整册'}")
        c4.write(f"**题量**：{sum(p['type_counts'].values())} 道")
        st.write(f"**难度分布**：基础 {p['difficulty_ratio'].get('基础',0):.0%} / "
                 f"中等 {p['difficulty_ratio'].get('中等',0):.0%} / "
                 f"提升 {p['difficulty_ratio'].get('提升',0):.0%}")
        st.write(f"**题型题量**：" + "　".join(f"{t}{n}" for t, n in p["type_counts"].items() if n))
        st.markdown("</div>", unsafe_allow_html=True)

        bc1, bc2 = st.columns([1, 2])
        variants = bc1.selectbox("生成套数（A/B 对比）", [1, 2, 3], index=1)
        provider = bc2.selectbox("生成方式", meta["provider_options"],
                                 index=meta["provider_options"].index(meta["provider"])
                                 if meta["provider"] in meta["provider_options"] else 0,
                                 format_func=lambda x: {"mock": "本地规则生成器（无需 API）",
                                                        "doubao": "豆包大模型",
                                                        "openai": "OpenAI 兼容接口"}.get(x, x))
        if provider != "mock" and not meta.get("llm_ready"):
            st.warning("当前未配置大模型密钥，将自动回退本地生成器")

        if st.button("🚀 开始智能组卷", type="primary", use_container_width=True):
            payload = {**p, "provider": provider, "verify": True,
                       "pop_size": 40, "generations": 60, "extra_ratio": 0.4}
            _do_generate(payload, variants)

        if st.button("转入精确模式微调", use_container_width=True):
            _sync_parsed_to_form(p, meta)
            st.session_state["wb_mode"] = "精确配置组卷"
            st.rerun()


def _sync_parsed_to_form(p: dict, meta: dict):
    st.session_state["wb_grade"] = p["grade"]
    st.session_state["wb_semester"] = p["semester"]
    st.session_state["wb_title"] = p.get("title", "")
    st.session_state["wb_duration"] = p.get("duration", 60)
    st.session_state["wb_d1"] = float(p["difficulty_ratio"].get("基础", 0.5))
    st.session_state["wb_d2"] = float(p["difficulty_ratio"].get("中等", 0.35))
    for t in meta["question_types"]:
        st.session_state[f"cnt_{t}"] = int(p["type_counts"].get(t, 0))
        st.session_state[f"sc_{t}"] = float(p["type_scores"].get(t, 2))
    st.session_state["wb_units"] = p.get("units", [])
    if p.get("stage"):
        st.session_state["wb_stage"] = p["stage"]


def _page_form(meta: dict, stages: dict):
    left, right = st.columns([1, 2])
    with left:
        st.subheader("① 基本信息")
        grade = st.selectbox("年级", [3, 4, 5, 6], index=0, key="wb_grade")
        semester = st.selectbox("学期", [1, 2], format_func=lambda x: "上册" if x == 1 else "下册",
                                key="wb_semester")
        title = st.text_input("试卷标题", value="", key="wb_title")
        duration = st.number_input("考试时长（分钟）", 20, 180, 60, step=10, key="wb_duration")

        st.subheader("② 学习阶段（一键联动难度与题型）")
        cur_stage = st.session_state.get("wb_stage", "复习")
        sc = st.columns(3)
        for i, s in enumerate(["初学", "复习", "深入"]):
            with sc[i]:
                if st.button(s, use_container_width=True,
                             type="primary" if cur_stage == s else "secondary",
                             key=f"stagebtn_{s}"):
                    apply_stage_to_state(s, meta)
                    st.rerun()
        if cur_stage in stages:
            st.caption(f"{cur_stage}：{stages[cur_stage].get('desc','')}（范围：{stages[cur_stage].get('scope','')}）")
        if st.session_state.get("wb_stage_changed"):
            st.session_state["wb_stage_changed"] = False

        st.subheader("③ 单元范围")
        units = load_units(grade, semester)
        unit_labels = {f"{u['unit']}（{u['domain']}，{u['points']} 个知识点）": u["unit"]
                       for u in units}
        picked_labels = st.multiselect("指定单元（不选表示整册覆盖）",
                                       list(unit_labels), key="wb_units")
        picked_units = [unit_labels[x] for x in picked_labels]

        with st.expander("高级：指定知识点（不选则按单元/整册）"):
            kps = load_knowledge(grade, semester) or []
            cand = [k for k in kps if not picked_units or k["unit"] in picked_units]
            labels = {f"{k['unit']}·{k['name']}": k["code"] for k in cand}
            picked_kp = st.multiselect("指定知识点", list(labels), key="wb_kps")
            picked_codes = [labels[x] for x in picked_kp]
        if not picked_units:
            picked_codes = []

        st.subheader("④ 难度分布")
        d1 = st.slider("基础题占比", 0.0, 1.0, st.session_state.get("wb_d1", 0.5), 0.05, key="wb_d1")
        d2 = st.slider("中等题占比", 0.0, 1.0, st.session_state.get("wb_d2", 0.35), 0.05, key="wb_d2")
        d3 = max(0.0, round(1 - d1 - d2, 2))
        st.caption(f"提升题占比自动为 {d3}")

        st.subheader("⑤ 生成设置")
        provider = st.selectbox("生成方式", meta["provider_options"],
                                index=meta["provider_options"].index(meta["provider"])
                                if meta["provider"] in meta["provider_options"] else 0,
                                format_func=lambda x: {"mock": "本地规则生成器（无需 API）",
                                                       "doubao": "豆包大模型",
                                                       "openai": "OpenAI 兼容接口"}.get(x, x))
        verify = st.checkbox("启用生成后自动校验", value=True)
        with st.expander("遗传算法参数"):
            pop_size = st.slider("种群规模", 10, 100, 40, 10)
            generations = st.slider("迭代代数", 10, 200, 60, 10)
            extra = st.slider("候选题冗余系数", 0.0, 2.0, 0.4, 0.2)
        if provider != "mock" and not meta.get("llm_ready"):
            st.warning("当前未配置大模型密钥，将自动回退本地生成器（可在 .env 中配置）")

    with right:
        counts, score_cfg, total = _blueprint_editor(meta, cur_stage, stages)
        st.divider()
        bc1, bc2 = st.columns([1, 2])
        variants = bc1.selectbox("生成套数（A/B 对比）", [1, 2, 3], index=0, key="wb_variants_form")
        bc2.info(f"合计 {sum(counts.values())} 题，总分 {round(total, 1)} 分")
        if st.button("🚀 开始智能组卷", type="primary", use_container_width=True):
            payload = _collect_form_payload(
                meta, grade, semester, title, duration, picked_units, picked_codes,
                counts, score_cfg, provider, verify, pop_size, generations, extra, cur_stage)
            _do_generate(payload, variants)


def _blueprint_editor(meta: dict, stage: str, stages: dict):
    st.subheader("题型与分值配置")
    if stage in stages:
        st.caption(f"当前阶段「{stage}」已按教学侧重建议题量，可手动调整")
    types = meta["question_types"]
    defaults = meta["default_counts"]
    scores = meta["default_scores"]
    cols = st.columns(len(types))
    counts, score_cfg = {}, {}
    for col, t in zip(cols, types):
        with col:
            counts[t] = st.number_input(f"{t}题量", 0, 40,
                                        int(st.session_state.get(f"cnt_{t}", defaults.get(t, 5))),
                                        key=f"cnt_{t}")
            score_cfg[t] = st.number_input(f"{t}分值", 1.0, 20.0,
                                           float(st.session_state.get(f"sc_{t}", scores.get(t, 2))),
                                           step=0.5, key=f"sc_{t}")
    total = sum(counts[t] * score_cfg[t] for t in types)
    return counts, score_cfg, total


def _do_generate(payload: dict, variants: int):
    st.session_state.pop("paper", None)
    st.session_state.pop("batch_result", None)
    with st.spinner("正在生成候选题、自动校验并执行遗传算法组卷…"):
        if variants and variants > 1:
            batch = api_post("/api/papers/batch", {**payload, "variants": variants})
            if batch:
                st.session_state["batch_result"] = batch
                st.success(f"已生成 {len(batch.get('papers', []))} 套试卷，可对比挑选")
        else:
            paper = api_post("/api/papers", payload)
            if paper:
                st.session_state["paper"] = paper
                st.success(f"组卷完成，用时 {paper['metrics'].get('elapsed')} 秒")


def _render_batch_result(batch: dict):
    comp = batch.get("comparison") or {}
    rows = comp.get("rows") or []
    papers = batch.get("papers") or []
    st.divider()
    st.subheader("📊 多套试卷对比")
    if rows:
        import pandas as pd
        df = pd.DataFrame([{"版本": r["name"], "覆盖率(%)": r["coverage"],
                            "平均质量": r["avg_quality"], "适应度": r["fitness"],
                            "校验通过率(%)": r["pass_rate"], "题量": r["n"],
                            "耗时(s)": r["elapsed"]} for r in rows])
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.success(f"🌟 综合推荐：{comp.get('best', '—')}（覆盖率 / 质量 / 适应度最优）")
    names = [f"{chr(65+i)}卷 · {p.get('title','')}（#{p.get('id')}）" for i, p in enumerate(papers)]
    if names:
        choice = st.radio("查看试卷", names, horizontal=True, key="batch_view")
        idx = names.index(choice)
        paper = papers[idx]
        export_buttons(paper)
        render_paper(paper)
    if st.button("清空对比预览", use_container_width=True):
        st.session_state.pop("batch_result", None)
        st.rerun()


# ------------------------------- 其他页面 -------------------------------
def page_papers():
    papers = api_get("/api/papers") or []
    if not papers:
        st.info("试卷库为空，请先到「组卷工作台」生成试卷。")
        return
    st.subheader(f"试卷库（{len(papers)} 份）")
    st.dataframe(
        [{"编号": p["id"], "标题": p["title"], "年级": p["grade"], "学期": p["semester"],
          "总分": p["total_score"], "耗时(s)": p["metrics"].get("elapsed"),
          "覆盖率": p["metrics"].get("coverage"), "创建时间": p["created_at"]} for p in papers],
        use_container_width=True, hide_index=True)
    pid = st.selectbox("查看试卷", [p["id"] for p in papers],
                       format_func=lambda x: f"#{x} " + next(p["title"] for p in papers if p["id"] == x))
    if pid:
        paper = api_get(f"/api/papers/{pid}")
        if not paper:
            return
        c1, c2, c3 = st.columns([1, 1, 2])
        docx = fetch_file(pid, "docx")
        c1.download_button("⬇️ Word", docx or b"", file_name=f"试卷_{pid}.docx",
                           use_container_width=True, disabled=not docx)
        pdf = fetch_file(pid, "pdf")
        c2.download_button("⬇️ PDF", pdf or b"", file_name=f"试卷_{pid}.pdf",
                           use_container_width=True, disabled=not pdf)
        if c3.button("🗑 删除该试卷"):
            api_delete(f"/api/papers/{pid}")
            st.success("已删除")
            st.rerun()
        render_paper(paper, show_metrics=False)


def page_bank():
    st.subheader("试题库")
    meta = load_meta() or {"question_types": ["选择", "填空", "判断", "计算", "应用"],
                           "difficulties": ["基础", "中等", "提升"]}
    c1, c2, c3, c4 = st.columns(4)
    qtype = c1.selectbox("题型", ["全部"] + meta["question_types"])
    diff = c2.selectbox("难度", ["全部"] + meta["difficulties"])
    grade = c3.selectbox("年级", ["全部", 3, 4, 5, 6])
    keyword = c4.text_input("关键词（题干/知识点）")
    params = {"limit": 300}
    if qtype != "全部":
        params["qtype"] = qtype
    if diff != "全部":
        params["difficulty"] = diff
    if grade != "全部":
        params["grade"] = grade
    if keyword:
        params["keyword"] = keyword
    qs = api_get("/api/questions", **params) or []
    st.caption(f"共 {len(qs)} 道（最多显示 300 道）")
    if qs:
        st.dataframe(
            [{"编号": q["id"], "题型": q["type"], "知识点": q["knowledge_name"],
              "难度": q["difficulty"], "质量": q["quality"], "题干": q["stem"][:40],
              "来源": q["source"]} for q in qs],
            use_container_width=True, hide_index=True)
        sel = st.selectbox("查看详情", [q["id"] for q in qs],
                           format_func=lambda x: f"#{x} " + next(q["stem"][:30] for q in qs if q["id"] == x))
        q = next(q for q in qs if q["id"] == sel)
        render_question(q, 1)
        if st.button("删除该题"):
            api_delete(f"/api/questions/{sel}")
            st.rerun()


def page_knowledge():
    meta = load_meta()
    if not meta:
        return
    ks = meta["knowledge"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("知识点总数", ks["total"])
    c2.metric("单元数", ks["units"])
    c3.metric("覆盖年级", len(ks["by_grade"]))
    c4.metric("知识领域", len(ks["by_domain"]))
    st.bar_chart({"知识点数量": ks["by_grade"]}, height=220)
    st.bar_chart({d: c for d, c in ks["by_domain"]}, height=220)

    grade = st.selectbox("查看年级", [3, 4, 5, 6], format_func=lambda x: f"{x} 年级")
    semester = st.selectbox("学期", [1, 2], format_func=lambda x: "上册" if x == 1 else "下册")
    tree = api_get("/api/knowledge/tree", grade=grade, semester=semester) or []
    for node in tree:
        for unit in node["units"].values():
            with st.expander(f"{unit['unit']}（{unit['domain']}，{len(unit['points'])} 个知识点）"):
                for p in unit["points"]:
                    st.markdown(f"- **{p['name']}**　{'、'.join(p['types'])}　"
                                f"<span style='color:#888'>{p['code']}</span>",
                                unsafe_allow_html=True)


def page_about():
    meta = load_meta()
    health = api_get("/api/health")
    stats = api_get("/api/stats")
    st.subheader("系统状态")
    c1, c2 = st.columns(2)
    with c1:
        st.write("后端接口：", API)
        st.write("当前生成方式：", (health or {}).get("provider"))
        st.write("大模型可用：", "是" if (health or {}).get("llm_ready") else "否（使用本地生成器）")
    with c2:
        if stats:
            st.write("知识点：", stats["knowledge_points"])
            st.write("题库题目：", stats["questions"])
            st.write("试卷数量：", stats["papers"])
            st.write("平均质量分：", stats["avg_quality"])
    st.divider()
    st.markdown("""
### 本系统创新交互
- **一句话智能组卷**：自然语言描述需求 → AI 自动解析为年级/单元/阶段/难度/题型参数
- **学习阶段模式**：初学 / 复习 / 深入，一键联动难度分布与题型侧重
- **多套 A/B 对比生成**：一次生成多套，按覆盖率/质量/适应度智能推荐最优版本
- **试卷质量雷达图**：覆盖、难度拟合、质量、校验、适应度五维可视化 + AI 智能点评

### 配置豆包大模型
1. 复制 `.env.example` 为 `.env`；
2. 填写 `ARK_API_KEY`（火山方舟控制台获取），`ARK_MODEL` 可填接入点 ID（`ep-xxx`）或模型名；
3. 把 `LLM_PROVIDER` 改为 `doubao`；
4. 重启后端服务。
""")


# ------------------------------- 入口 -------------------------------
PAGES = {
    "组卷工作台": page_workbench,
    "试卷库": page_papers,
    "试题库": page_bank,
    "知识点体系": page_knowledge,
    "系统状态": page_about,
}

with st.sidebar:
    st.title("📐 小学数学自动组卷")
    st.caption("基于大模型 + 遗传算法的混合智能组卷系统")
    choice = st.radio("功能导航", list(PAGES), label_visibility="collapsed")
    st.divider()
    st.caption("运行模式：" + ("本地直连（无后端）" if LOCAL else f"接口模式 {API}"))
    if st.button("刷新元数据", use_container_width=True):
        load_meta.clear()
        load_knowledge.clear()
        load_units.clear()
        st.rerun()

PAGES[choice]()
