"""核心模块单元测试。

运行：pytest -q
"""

from __future__ import annotations

import os
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TMP = Path(tempfile.mkdtemp(prefix="mathpaper_"))
os.environ["DB_PATH"] = str(TMP / "test.db")

from app import db, pipeline  # noqa: E402
from app.constants import QUESTION_TYPES  # noqa: E402
from app.exporter import export_docx, export_pdf  # noqa: E402
from app.ga import PaperGA, greedy_assembly, random_assembly  # noqa: E402
from app.knowledge_data import ALL_POINTS, stats as kp_stats  # noqa: E402
from app.localgen import LocalGenerator, fmt  # noqa: E402
from app.validator import safe_eval, validate_question  # noqa: E402


def test_knowledge_base():
    s = kp_stats()
    assert s["total"] >= 300, "核心知识点数量应不少于 300"
    assert s["units"] >= 50
    assert len(s["by_grade"]) == 8
    for p in ALL_POINTS:
        assert p["grade"] in (3, 4, 5, 6)
        assert p["domain"] in ("数与代数", "图形与几何", "统计与概率", "综合与实践")
        assert p["keywords"] and p["types"]
        assert p["code"].count("-") == 2


def test_safe_eval():
    assert safe_eval("1+2*3") == 7
    assert safe_eval("(1+2)*3") == 9
    assert safe_eval("1.2*3.5") == Fraction("4.2")
    assert safe_eval("3/4+1/4") == 1
    assert safe_eval("2**3") == 8
    try:
        safe_eval("__import__('os')")
        raise AssertionError("不应允许函数调用")
    except Exception:  # noqa: BLE001
        pass


def test_local_generator_all_points():
    """全部知识点 × 其支持的题型都要能生成通过校验的题目。"""
    gen = LocalGenerator(seed=42)
    bad = []
    for kp in ALL_POINTS:
        for qtype in kp["types"]:
            q = gen.generate(kp, qtype, "基础")
            assert q["stem"] and q["answer"], (kp["name"], qtype)
            vq = validate_question(q, kp, None)
            if not vq["passed"]:
                bad.append((kp["name"], qtype, [c["detail"] for c in vq["checks"]
                                                if c["hard"] and not c["passed"]]))
    assert not bad, f"以下题目未通过校验：{bad[:5]}"


def test_validator_catches_wrong_answer():
    kp = next(p for p in ALL_POINTS if p["name"] == "小数乘小数")
    q = {"type": "计算", "stem": "计算：1.2×3.5", "options": [], "answer": "4.1",
         "analysis": "1.2×3.5=4.2", "knowledge_code": kp["code"], "difficulty": "基础",
         "answer_expression": "1.2*3.5", "source": "llm"}
    vq = validate_question(q, kp)
    assert not vq["passed"]
    recompute = next(c for c in vq["checks"] if c["name"] == "答案复算")
    assert not recompute["passed"]


def test_validator_multi_answer_skipped():
    kp = next(p for p in ALL_POINTS if p["name"] == "分数各部分的名称")
    q = {"type": "填空", "stem": "3/4 的分子是（　），分母是（　）。", "options": [],
         "answer": "3；4", "analysis": "分子是 3，分母是 4。", "knowledge_code": kp["code"],
         "difficulty": "基础", "answer_expression": "", "source": "llm"}
    vq = validate_question(q, kp)
    assert vq["passed"]


def test_fmt():
    assert fmt(Fraction(7, 2)) == "3.5"
    assert fmt(Fraction(3)) == "3"
    assert fmt(Fraction(1, 3)) == "1/3"


def test_blueprint_and_ga():
    db.init_db(force=True)
    paper = pipeline.run_pipeline({
        "grade": 4, "semester": 1, "provider": "mock",
        "type_counts": {"选择": 5, "填空": 4, "判断": 3, "计算": 2, "应用": 2},
        "type_scores": {"选择": 2, "填空": 2, "判断": 2, "计算": 5, "应用": 6},
        "difficulty_ratio": {"基础": 0.5, "中等": 0.3, "提升": 0.2},
        "pop_size": 12, "generations": 12,
    })
    assert paper["total_score"] == 5 * 2 + 4 * 2 + 3 * 2 + 2 * 5 + 2 * 6
    assert len(paper["items"]) == 16
    sections = paper["sections"]
    assert set(sections) == set(QUESTION_TYPES)
    for qtype, qs in sections.items():
        assert len(qs) == {"选择": 5, "填空": 4, "判断": 3, "计算": 2, "应用": 2}[qtype]
    m = paper["metrics"]
    assert m["coverage"] >= 0.5
    assert m["pass_rate"] > 50
    assert 0 <= m["fitness"] <= 1


def test_assembly_strategies_comparable():
    db.init_db()
    kps = [p for p in ALL_POINTS if p["grade"] == 3 and p["semester"] == 1]
    gen = LocalGenerator(seed=7)
    pool = []
    for kp in kps:
        for qtype in kp["types"]:
            q = gen.generate(kp, qtype, "基础")
            pool.append(validate_question(q, kp, None))
    bp = {"选择": {"count": 4, "score": 2}, "填空": {"count": 3, "score": 2}}
    ga = PaperGA(pool, bp, [k["code"] for k in kps],
                 {"基础": 0.5, "中等": 0.35, "提升": 0.15}, pop_size=10, generations=8)
    res = ga.solve()
    assert len(res["items"]) == 7
    rand_items = random_assembly(pool, bp)
    greedy_items = greedy_assembly(pool, bp, [k["code"] for k in kps])
    assert len(rand_items) == 7 and len(greedy_items) == 7


def test_export_docx_pdf():
    paper = pipeline.run_pipeline({
        "grade": 5, "semester": 2, "provider": "mock",
        "type_counts": {"选择": 3, "填空": 2, "判断": 2, "计算": 1, "应用": 1},
        "type_scores": {}, "pop_size": 8, "generations": 6,
    })
    d = TMP / "t.docx"
    p = TMP / "t.pdf"
    export_docx(paper, d)
    export_pdf(paper, p)
    assert d.stat().st_size > 8000
    assert p.stat().st_size > 2000


def test_api_smoke():
    from app import api  # noqa: PLC0415

    assert api.health()["status"] == "ok"
    meta = api.meta()
    assert meta["question_types"] == QUESTION_TYPES
    assert api.knowledge(grade=3)
    assert api.knowledge_tree(grade=3, semester=1)
