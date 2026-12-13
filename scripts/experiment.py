"""论文实验脚本：生成质量评估、组卷效果对比、系统性能测试。

运行：py scripts/experiment.py
输出：控制台 Markdown 表格 + data/experiment_report.md
"""

from __future__ import annotations

import random
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, pipeline  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.constants import DEFAULT_DIFFICULTY_RATIO, DIFFICULTIES, QUESTION_TYPES  # noqa: E402
from app.ga import PaperGA, greedy_assembly, random_assembly  # noqa: E402
from app.knowledge_data import ALL_POINTS, filter_points  # noqa: E402
from app.localgen import LocalGenerator  # noqa: E402
from app.validator import validate_question  # noqa: E402

RNG = random.Random(2027)


# ---------------------------------------------------------------- 实验一
def experiment_quality(sample_per_grade: int = 20, per_kp: int = 4):
    """生成质量评估：答案正确率 / 知识点匹配率 / 难度符合度 / 平均质量分。"""
    rows = []
    total = recomputable = recompute_ok = 0
    know_ok = 0
    diff_ok = 0
    qualities = []
    duration = 0.0
    details = []

    for grade in (3, 4, 5, 6):
        kps = filter_points(grade=grade)
        picked = RNG.sample(kps, min(sample_per_grade, len(kps)))
        for kp in picked:
            types = kp["types"] or QUESTION_TYPES
            for i in range(per_kp):
                qtype = types[i % len(types)]
                difficulty = DIFFICULTIES[i % len(DIFFICULTIES)]
                started = time.time()
                q = LocalGenerator(seed=RNG.randrange(10 ** 6)).generate(kp, qtype, difficulty)
                duration += time.time() - started
                vq = validate_question(q, kp, None)
                total += 1
                qualities.append(vq["quality"])
                checks = {c["name"]: c for c in vq["checks"]}
                if not checks["答案复算"].get("skipped"):
                    recomputable += 1
                    if checks["答案复算"]["passed"]:
                        recompute_ok += 1
                if checks["知识点匹配"]["passed"]:
                    know_ok += 1
                if vq.get("difficulty_estimate") == difficulty:
                    diff_ok += 1
                if not vq["passed"]:
                    details.append((kp["name"], qtype, checks["答案复算"]["detail"]))
        rows.append((f"{grade} 年级", min(sample_per_grade, len(kps)) * per_kp))

    result = {
        "样本量": total,
        "答案正确率": round(recompute_ok / max(1, recomputable) * 100, 1),
        "知识点匹配率": round(know_ok / max(1, total) * 100, 1),
        "难度估计一致率": round(diff_ok / max(1, total) * 100, 1),
        "平均质量分": round(statistics.mean(qualities), 1),
        "平均生成耗时(s)": round(duration / max(1, total), 4),
        "可复算样本": recomputable,
        "各年级样本": rows,
        "失败样例": details[:5],
    }
    return result


# ---------------------------------------------------------------- 实验二
def _build_pool(grade: int, semester: int):
    kps = filter_points(grade=grade, semester=semester)
    pool = []
    for kp in kps:
        for qtype in kp["types"]:
            for i, diff in enumerate(DIFFICULTIES):
                q = LocalGenerator(seed=RNG.randrange(10 ** 6)).generate(kp, qtype, diff)
                vq = validate_question(q, kp, None)
                if vq["passed"]:
                    pool.append(vq)
    return kps, pool


def _evaluate(items: list[dict], bp: dict, target_codes: list[str]) -> dict:
    """用统一口径评估一组试题的组卷质量。"""
    n = len(items)
    if not n:
        return {"覆盖率": 0, "难度偏差": 1, "知识点重复率": 1, "总分": 0, "适应度": 0}
    scores = {t: bp[t]["score"] for t in bp}
    total = sum(scores.get(q["type"], 2) for q in items)
    weighted = {d: 0.0 for d in DIFFICULTIES}
    for q in items:
        weighted[q.get("difficulty", "基础")] += scores.get(q["type"], 2)
    deviation = sum(abs(weighted[d] / total - DEFAULT_DIFFICULTY_RATIO[d])
                    for d in DIFFICULTIES) / 2
    codes = [q.get("knowledge_code") for q in items]
    coverage = len(set(codes) & set(target_codes)) / max(1, min(len(target_codes), n))
    dup_rate = 1 - len(set(codes)) / n
    quality = statistics.mean(q.get("quality", 60) for q in items) / 100
    fitness = (0.32 * min(1, coverage) + 0.28 * (1 - deviation)
               + 0.20 * quality + 0.20 * (1 - dup_rate))
    return {
        "覆盖率": round(min(1, coverage), 3),
        "难度偏差": round(deviation, 3),
        "知识点重复率": round(dup_rate, 3),
        "总分": round(total, 1),
        "适应度": round(fitness, 3),
    }


def experiment_assembly(grade: int = 5, semester: int = 1):
    kps, pool = _build_pool(grade, semester)
    bp = {"选择": {"count": 10, "score": 2}, "填空": {"count": 8, "score": 2},
          "判断": {"count": 5, "score": 2}, "计算": {"count": 6, "score": 5},
          "应用": {"count": 4, "score": 6}}
    target_codes = [k["code"] for k in kps]

    out = []
    # 传统随机抽题
    started = time.time()
    items = random_assembly(pool, bp, seed=1)
    rows = _evaluate(items, bp, target_codes)
    rows.update({"方法": "传统随机组卷", "耗时(s)": round(time.time() - started, 3)})
    out.append(rows)

    # 贪心（知识点优先）
    started = time.time()
    items = greedy_assembly(pool, bp, target_codes)
    rows = _evaluate(items, bp, target_codes)
    rows.update({"方法": "贪心组卷", "耗时(s)": round(time.time() - started, 3)})
    out.append(rows)

    # 遗传算法（本文方法）
    started = time.time()
    ga = PaperGA(pool, bp, target_codes, DEFAULT_DIFFICULTY_RATIO,
                 pop_size=40, generations=60, seed=1)
    res = ga.solve()
    elapsed = time.time() - started
    rows = _evaluate(res["items"], bp, target_codes)
    rows.update({"方法": "本文方法（大模型/规则生成+GA）", "耗时(s)": round(elapsed, 3)})
    out.append(rows)

    return {"年级": f"{grade}-{semester}", "题库规模": len(pool), "结果": out,
            "适应度收敛": res["history"][:60]}


# ---------------------------------------------------------------- 实验三
def experiment_performance():
    cases = [
        {"选择": 5, "填空": 4, "判断": 3, "计算": 2, "应用": 2},
        {"选择": 10, "填空": 8, "判断": 5, "计算": 6, "应用": 4},
        {"选择": 15, "填空": 12, "判断": 8, "计算": 8, "应用": 6},
    ]
    out = []
    for counts in cases:
        started = time.time()
        paper = pipeline.run_pipeline({
            "grade": 4, "semester": 2, "provider": "mock", "type_counts": counts,
            "type_scores": {}, "difficulty_ratio": {}, "pop_size": 40, "generations": 60,
        })
        elapsed = time.time() - started
        m = paper["metrics"]
        out.append({
            "题量": sum(counts.values()),
            "总分": paper["total_score"],
            "总耗时(s)": round(elapsed, 2),
            "生成耗时(s)": m["gen_elapsed"],
            "GA耗时(s)": m["ga_elapsed"],
            "候选数": m["candidates"],
            "通过率(%)": m["pass_rate"],
            "覆盖率": round(m["coverage"] * 100, 1),
        })
    return out


# ---------------------------------------------------------------- 输出
def table(rows: list[dict]) -> str:
    if not rows:
        return ""
    keys = list(rows[0].keys())
    lines = ["| " + " | ".join(keys) + " |",
             "| " + " | ".join(["---"] * len(keys)) + " |"]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(k, "")) for k in keys) + " |")
    return "\n".join(lines)


def main():
    db.init_db()
    print("=" * 60)
    print("实验一 试题生成质量评估")
    q = experiment_quality()
    print(table([{k: q[k] for k in ("样本量", "答案正确率", "知识点匹配率", "难度估计一致率",
                                    "平均质量分", "平均生成耗时(s)")}]))
    print("可复算样本：", q["可复算样本"], "失败样例：", q["失败样例"])

    print("\n实验二 组卷效果对比")
    a = experiment_assembly()
    print("候选题库规模：", a["题库规模"])
    print(table(a["结果"]))

    print("\n实验三 系统性能测试")
    p = experiment_performance()
    print(table(p))

    report = [
        "# 实验结果报告",
        f"\n生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}　生成方式：本地规则生成器（provider=mock）\n",
        "## 一、试题生成质量评估",
        table([{k: q[k] for k in ("样本量", "答案正确率", "知识点匹配率", "难度估计一致率",
                                  "平均质量分", "平均生成耗时(s)")}]),
        f"\n可复算样本 {q['可复算样本']} 道。答案正确率只统计给出可复算算式的题目。",
        "难度估计一致率是规则难度估计与标注难度的一致比例，用于说明纯规则判定难度的局限。\n",
        "## 二、组卷效果对比",
        f"候选题库规模：{a['题库规模']} 道\n",
        table(a["结果"]),
        "\n## 三、系统性能测试",
        table(p),
        "\n## 四、遗传算法适应度收敛（前 60 代）",
        "```",
        " -> ".join(f"{x:.4f}" for x in a["适应度收敛"]),
        "```",
    ]
    path = DATA_DIR / "experiment_report.md"
    path.write_text("\n".join(report), encoding="utf-8")
    db.log_experiment("full_experiment", {"quality": q, "assembly": a, "performance": p})
    print(f"\n报告已写入：{path}")


if __name__ == "__main__":
    main()
