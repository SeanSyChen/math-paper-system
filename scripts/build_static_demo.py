"""生成静态演示页（dist/index.html）。

页面完全自包含（内联样式与 SVG，无外部依赖），用于公开访问的成果展示：
系统介绍、总体架构、组卷流程、真实生成的样例试卷、实验数据、知识点覆盖情况。

用法：py scripts/build_static_demo.py [--out dist/index.html]
"""

from __future__ import annotations

import html
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, pipeline  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.knowledge_data import GRADE_TEXT, stats as kp_stats  # noqa: E402

TYPE_ORDER = ["选择", "填空", "判断", "计算", "应用"]
CN_NUM = ["一", "二", "三", "四", "五"]


def esc(text) -> str:
    return html.escape(str(text), quote=True)


def make_paper():
    db.init_db()
    paper = pipeline.run_pipeline({
        "title": "四年级上册数学单元测试卷（自动生成）",
        "grade": 4, "semester": 1, "provider": "mock",
        "type_counts": {"选择": 8, "填空": 6, "判断": 4, "计算": 4, "应用": 3},
        "type_scores": {"选择": 2, "填空": 2, "判断": 2, "计算": 5, "应用": 6},
        "difficulty_ratio": {"基础": 0.5, "中等": 0.35, "提升": 0.15},
        "duration": 60, "verify": True, "extra_ratio": 0.6,
        "pop_size": 40, "generations": 60, "seed": 2027,
    })
    return paper


def read_report_tables() -> dict[str, list[list[str]]]:
    """从实验报告中解析 Markdown 表格（顺序返回）。"""
    path = DATA_DIR / "experiment_report.md"
    tables: list[list[list[str]]] = []
    if not path.exists():
        return {}
    rows: list[list[str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if set("".join(cells)) <= {"-", " "}:
                continue
            rows.append(cells)
        elif rows:
            tables.append(rows)
            rows = []
    if rows:
        tables.append(rows)
    keys = ["quality", "assembly", "performance"]
    return {k: t for k, t in zip(keys, tables)}


def table_html(rows: list[list[str]], highlight_last: bool = False) -> str:
    if not rows:
        return "<p class='muted'>暂无数据</p>"
    head, body = rows[0], rows[1:]
    out = ["<div class='tbl'><table><thead><tr>"]
    out += [f"<th>{esc(h)}</th>" for h in head]
    out.append("</tr></thead><tbody>")
    for i, r in enumerate(body):
        cls = " class='best'" if highlight_last and i == len(body) - 1 else ""
        out.append(f"<tr{cls}>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def bars(data: dict[str, float], unit: str = "", color: str = "#3b6cf6") -> str:
    if not data:
        return ""
    top = max(data.values()) or 1
    parts = []
    for k, v in data.items():
        pct = max(3, round(v / top * 100))
        parts.append(
            f"<div class='bar-row'><span class='bar-label'>{esc(k)}</span>"
            f"<span class='bar-track'><span class='bar-fill' "
            f"style='width:{pct}%;background:{color}'></span></span>"
            f"<span class='bar-val'>{esc(v)}{esc(unit)}</span></div>")
    return "<div class='bars'>" + "".join(parts) + "</div>"


def paper_html(paper: dict) -> str:
    out = []
    for idx, qtype in enumerate(TYPE_ORDER):
        qs = (paper.get("sections") or {}).get(qtype) or []
        if not qs:
            continue
        subtotal = sum(q.get("score", 0) for q in qs)
        out.append(
            f"<h4 class='sec'>{CN_NUM[idx]}、{qtype}题"
            f"<span class='sec-sub'>每小题 {_num(qs[0].get('score'))} 分，共 {_num(subtotal)} 分</span></h4>")
        for i, q in enumerate(qs, 1):
            opts = ""
            if q.get("options"):
                opts = "<div class='opts'>" + "".join(
                    f"<span>{esc(o)}</span>" for o in q["options"]) + "</div>"
            out.append(
                f"<div class='q'><div class='q-head'><b>{i}.</b> <span>{esc(q['stem'])}</span></div>"
                f"{opts}<details><summary>答案与解析</summary>"
                f"<div class='ans'><b>答案：</b>{esc(q['answer'])}<br>"
                f"<b>解析：</b>{esc(q.get('analysis') or '略')}<br>"
                f"<span class='meta'>知识点：{esc(q.get('knowledge_name', ''))}　"
                f"难度：{esc(q.get('difficulty', ''))}　"
                f"质量分：{esc(q.get('quality', ''))}　校验："
                f"{'通过' if q.get('passed') else '未通过'}</span>"
                f"</div></details></div>")
    return "".join(out)


def _num(x) -> str:
    try:
        v = float(x)
        return str(int(v)) if v.is_integer() else f"{v:g}"
    except (TypeError, ValueError):
        return str(x)


ARCH_LAYERS = [
    ("用户交互层", "Streamlit 页面", "参数配置 · 试卷预览 · 答案解析 · 一键导出"),
    ("业务逻辑层", "Python + FastAPI", "参数解析 · 组卷调度 · 试题校验 · 接口服务"),
    ("大模型能力层", "豆包开放 API", "试题生成 · 答案计算 · 解析生成 · 失败回退"),
    ("数据层", "SQLite", "知识点体系 · 试题库 · 试卷与组卷指标"),
]

STEPS = [
    ("参数拆解", "把年级、知识点、题型题量、难度分布拆成细粒度题量分配矩阵"),
    ("批量生成", "按五类题型提示模板并发调用大模型，每题附可复算算式"),
    ("自动校验", "结构检查、答案复算、知识点匹配、题干完整性、相似度去重"),
    ("遗传算法组卷", "以覆盖率、难度分布、质量、多样性与总分为适应度搜索最优组合"),
    ("预览导出", "在线预览答案与解析，导出 Word / PDF 试卷"),
]


def build(out_path: Path, paper: dict) -> Path:
    ks = kp_stats()
    m = paper.get("metrics", {})
    tables = read_report_tables()
    assembly = tables.get("assembly", [])
    quality = tables.get("quality", [])
    perf = tables.get("performance", [])

    # 组卷对比柱状图：从 assembly 表提取适应度
    cmp_bars = ""
    if assembly and len(assembly) > 1:
        data = {}
        for row in assembly[1:]:
            if len(row) >= 6:
                data[row[5]] = float(row[4]) * 100
        cmp_bars = bars({k: round(v, 1) for k, v in data.items()}, unit="分", color="#2f8f5b")

    arch = "".join(
        f"<div class='layer'><div class='layer-name'>{esc(n)}<span>{esc(t)}</span></div>"
        f"<div class='layer-desc'>{esc(d)}</div></div>" for n, t, d in ARCH_LAYERS)
    steps = "".join(
        f"<div class='step'><div class='step-no'>{i}</div>"
        f"<div><div class='step-t'>{esc(t)}</div><div class='step-d'>{esc(d)}</div></div></div>"
        for i, (t, d) in enumerate(STEPS, 1))

    grade_bars = bars({g: v for g, v in ks["by_grade"].items()}, unit=" 个")
    domain_bars = bars({d: c for d, c in ks["by_domain"]}, unit=" 个", color="#e0851f")

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>基于大模型的小学数学自动组卷系统</title>
<style>
:root{{--ink:#16213a;--sub:#5b667c;--line:#e4e9f2;--bg:#f6f8fc;--brand:#2f5bd8;--ok:#2f8f5b}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);
font-family:"PingFang SC","Microsoft YaHei","Segoe UI",system-ui,sans-serif;line-height:1.7}}
.wrap{{max-width:1080px;margin:0 auto;padding:0 20px 72px}}
header{{background:linear-gradient(135deg,#1d2f66,#2f5bd8 55%,#4d8ef7);color:#fff;padding:64px 20px 56px}}
header .wrap{{padding-bottom:0}}
h1{{font-size:34px;margin:0 0 12px;letter-spacing:.5px}}
.lede{{font-size:16px;opacity:.93;max-width:760px;margin:0}}
.badge{{display:inline-block;margin-top:22px;background:rgba(255,255,255,.16);
border:1px solid rgba(255,255,255,.35);padding:6px 14px;border-radius:999px;font-size:13px}}
section{{background:#fff;border:1px solid var(--line);border-radius:16px;padding:28px 30px;
margin-top:22px;box-shadow:0 6px 22px rgba(23,42,84,.05)}}
h2{{font-size:21px;margin:0 0 6px}}
h2 .en{{font-size:12px;color:var(--sub);font-weight:400;margin-left:8px;letter-spacing:1px}}
.sub{{color:var(--sub);font-size:14px;margin:0 0 20px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}}
.card{{background:linear-gradient(180deg,#f7f9ff,#fff);border:1px solid var(--line);
border-radius:12px;padding:16px 18px}}
.card b{{display:block;font-size:26px;color:var(--brand)}}
.card span{{font-size:13px;color:var(--sub)}}
.layer{{display:flex;gap:16px;align-items:center;border:1px dashed #c9d6ef;border-radius:12px;
padding:14px 18px;margin-bottom:10px;background:#fbfcff}}
.layer-name{{min-width:210px;font-weight:600}}
.layer-name span{{display:block;font-weight:400;font-size:12px;color:var(--sub)}}
.layer-desc{{font-size:14px;color:var(--sub)}}
.step{{display:flex;gap:14px;padding:12px 0;border-bottom:1px solid #eef1f7}}
.step:last-child{{border-bottom:0}}
.step-no{{flex:0 0 26px;height:26px;border-radius:50%;background:var(--brand);color:#fff;
font-size:13px;display:flex;align-items:center;justify-content:center;margin-top:3px}}
.step-t{{font-weight:600}}
.step-d{{font-size:14px;color:var(--sub)}}
.paper{{border:1px solid var(--line);border-radius:12px;padding:26px 28px;background:#fff}}
.paper-title{{text-align:center;font-size:22px;font-weight:700;margin-bottom:4px}}
.paper-sub{{text-align:center;color:var(--sub);font-size:13px;margin-bottom:22px}}
.sec{{font-size:15px;margin:22px 0 10px;border-left:4px solid var(--brand);padding-left:10px}}
.sec-sub{{font-weight:400;color:var(--sub);font-size:12px;margin-left:8px}}
.q{{padding:8px 0 4px}}
.q-head{{font-size:15px}}
.opts{{display:flex;flex-wrap:wrap;gap:10px 26px;padding:4px 0 2px 20px;font-size:14px;color:#333}}
details{{margin:2px 0 6px 20px}}
summary{{cursor:pointer;font-size:13px;color:var(--brand)}}
.ans{{font-size:13.5px;background:#f5f8ff;border-radius:8px;padding:10px 12px;margin-top:6px}}
.meta{{color:var(--sub);font-size:12px}}
.tbl{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th,td{{padding:9px 12px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}}
th{{background:#f4f7fd;color:var(--sub);font-weight:600;font-size:13px}}
tr.best td{{background:#f2fbf5;font-weight:600}}
.bars{{margin-top:6px}}
.bar-row{{display:flex;align-items:center;gap:10px;margin-bottom:8px;font-size:13px}}
.bar-label{{flex:0 0 96px;color:var(--sub)}}
.bar-track{{flex:1;height:10px;background:#eef2f9;border-radius:999px;overflow:hidden}}
.bar-fill{{display:block;height:100%;border-radius:999px}}
.bar-val{{flex:0 0 62px;text-align:right;color:var(--sub)}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:26px}}
pre{{background:#0f172a;color:#e6edf7;padding:16px 18px;border-radius:10px;overflow-x:auto;
font-size:13px;line-height:1.65}}
.note{{font-size:13px;color:var(--sub);border-left:3px solid #f0b429;background:#fffaf0;
padding:12px 14px;border-radius:8px}}
footer{{text-align:center;color:var(--sub);font-size:12.5px;margin-top:28px}}
@media(max-width:760px){{.grid2{{grid-template-columns:1fr}}.layer{{flex-direction:column;
align-items:flex-start;gap:6px}}.layer-name{{min-width:0}}h1{{font-size:26px}}}}
</style>
</head>
<body>
<header>
  <div class="wrap">
    <h1>基于大模型的小学数学自动组卷系统</h1>
    <p class="lede">把大语言模型的动态命题能力与传统组卷的约束控制机制结合：
    依据知识点与难度分布生成试题，经自动校验后由遗传算法完成多约束组卷，
    支持答案解析展示与 Word / PDF 导出。</p>
    <div class="badge">成果展示页 · 数据由系统真实生成 · 生成于 {datetime.now():%Y-%m-%d}</div>
  </div>
</header>

<div class="wrap">
  <section>
    <h2>系统概览<span class="en">OVERVIEW</span></h2>
    <p class="sub">湖南第一师范学院 计算机学院 · 数据科学与大数据技术 · 毕业设计</p>
    <div class="cards">
      <div class="card"><b>{ks['total']}</b><span>核心知识点</span></div>
      <div class="card"><b>{ks['units']}</b><span>教材单元</span></div>
      <div class="card"><b>3–6</b><span>覆盖年级</span></div>
      <div class="card"><b>5</b><span>题型（选择/填空/判断/计算/应用）</span></div>
      <div class="card"><b>{_num(paper.get('total_score'))}</b><span>本套样例试卷总分</span></div>
      <div class="card"><b>{m.get('elapsed', 0)}s</b><span>组卷耗时</span></div>
    </div>
  </section>

  <section>
    <h2>系统总体架构<span class="en">ARCHITECTURE</span></h2>
    <p class="sub">四层分层架构，前端交互、业务调度、模型能力与数据存储相互解耦</p>
    {arch}
  </section>

  <section>
    <h2>组卷流程<span class="en">PIPELINE</span></h2>
    <p class="sub">从参数输入到试卷导出的完整链路</p>
    {steps}
  </section>

  <section>
    <h2>样例试卷<span class="en">SAMPLE PAPER</span></h2>
    <p class="sub">由系统按“四年级上册 + 默认难度分布”自动生成的完整试卷，
    点击“答案与解析”可展开查看自动校验结果</p>
    <div class="paper">
      <div class="paper-title">{esc(paper.get('title', ''))}</div>
      <div class="paper-sub">时间：{paper.get('duration', 60)} 分钟　满分：
      {_num(paper.get('total_score'))} 分　共 {len(paper.get('items', []))} 题　
      知识点覆盖率 {round((m.get('coverage') or 0) * 100, 1)}%　
      校验通过率 {m.get('pass_rate', 0)}%</div>
      {paper_html(paper)}
    </div>
  </section>

  <section>
    <h2>实验数据<span class="en">EXPERIMENTS</span></h2>
    <p class="sub">试题生成质量评估与三种组卷方式对比（相同候选题库、相同组卷要求）</p>
    <h3 style="font-size:15px;margin:8px 0 6px">组卷效果对比</h3>
    {table_html(assembly, highlight_last=True)}
    {f"<h3 style='font-size:15px;margin:18px 0 6px'>综合适应度（越高越好）</h3>{cmp_bars}" if cmp_bars else ""}
    <h3 style="font-size:15px;margin:18px 0 6px">试题生成质量</h3>
    {table_html(quality)}
    <h3 style="font-size:15px;margin:18px 0 6px">系统性能</h3>
    {table_html(perf)}
    <p class="note">以上数据由本地规则生成器（provider=mock）产出，用于功能与算法验证；
    接入豆包大模型后可用同一脚本重新生成实验报告。</p>
  </section>

  <section>
    <h2>知识点覆盖<span class="en">KNOWLEDGE BASE</span></h2>
    <p class="sub">依据《义务教育数学课程标准（2022 年版）》与人教版教材梳理，四级层级结构</p>
    <div class="grid2">
      <div><h3 style="font-size:14px;color:var(--sub)">各册知识点数量</h3>{grade_bars}</div>
      <div><h3 style="font-size:14px;color:var(--sub)">各领域知识点数量</h3>{domain_bars}</div>
    </div>
  </section>

  <section>
    <h2>本地运行<span class="en">RUN LOCALLY</span></h2>
    <p class="sub">本页为静态展示，真实的参数化组卷需要在本机启动 Python 服务</p>
<pre>cd 小学数学自动组卷系统
py -m pip install -r requirements.txt      # 首次安装依赖
.\\start.ps1                                # 启动后端 8000 + 前端 8501</pre>
    <p class="note">配置豆包大模型：复制 .env.example 为 .env，填写 ARK_API_KEY 与 ARK_MODEL，
    并把 LLM_PROVIDER 改为 doubao；未配置时自动使用本地规则生成器。</p>
  </section>

  <footer>基于大模型的小学数学自动组卷系统 · 静态成果展示页 · {datetime.now():%Y}</footer>
</div>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
    return out_path


def main():
    out = ROOT / "dist" / "index.html"
    args = sys.argv[1:]
    if "--out" in args:
        out = Path(args[args.index("--out") + 1]).resolve()
    paper = make_paper()
    path = build(out, paper)
    size = path.stat().st_size
    print(f"静态页已生成：{path}（{size / 1024:.1f} KB）")


if __name__ == "__main__":
    main()
