"""组卷流水线：参数拆解 → 大模型批量生成 → 自动校验筛选 → 遗传算法组装 → 入库。"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import db, llm, prompts
from .constants import DEFAULT_BLUEPRINT, DEFAULT_DIFFICULTY_RATIO, DIFFICULTIES, QUESTION_TYPES
from .ga import PaperGA
from .knowledge_data import GRADE_TEXT, POINT_MAP, filter_points
from .localgen import LocalGenerator
from .validator import failed_reasons, validate_question


# --------------------------------- 单题生成 ---------------------------------
def _local_question(kp: dict, qtype: str, difficulty: str, seed: int | None = None) -> dict:
    return LocalGenerator(seed=seed).generate(kp, qtype, difficulty)


def _llm_question(kp: dict, qtype: str, difficulty: str, provider: str | None = None,
                  feedback: list[str] | None = None) -> dict:
    system, user = prompts.build_prompt(kp, qtype, difficulty, feedback=feedback)
    data, meta = llm.chat_json(system, user, temperature=0.75 if not feedback else 0.4,
                               provider=provider)
    if isinstance(data, list):
        data = data[0] if data else {}
    if not isinstance(data, dict):
        raise llm.LLMError("模型返回格式不是 JSON 对象")
    q = {
        "type": data.get("type") or qtype,
        "stem": str(data.get("stem", "")).strip(),
        "options": data.get("options") or [],
        "answer": str(data.get("answer", "")).strip(),
        "analysis": str(data.get("analysis", "")).strip(),
        "knowledge_code": kp["code"],
        "knowledge_name": kp["name"],
        "difficulty": difficulty,
        "grade": kp["grade"],
        "semester": kp["semester"],
        "domain": kp["domain"],
        "answer_expression": str(data.get("answer_expression", "") or "").strip(),
        "score": 2,
        "source": "llm",
        "provider": meta.get("provider", ""),
        "llm_meta": meta,
    }
    # 统一题型（模型可能写成英文）
    if q["type"] not in QUESTION_TYPES:
        q["type"] = qtype
    return q


def generate_one(kp: dict, qtype: str, difficulty: str, provider: str | None = None,
                 seed: int | None = None) -> dict:
    """生成一道题：优先大模型，失败回退本地规则生成器。"""
    provider = (provider or "mock").lower()
    if provider != "mock" and llm.available(provider):
        try:
            q = _llm_question(kp, qtype, difficulty, provider=provider)
            if not q["stem"] or not q["answer"]:
                raise llm.LLMError("模型返回缺少题干或答案")
            return q
        except Exception:  # noqa: BLE001  失败即回退
            q = _local_question(kp, qtype, difficulty, seed=seed)
            q["note"] = "大模型调用失败，已回退本地生成器"
            return q
    return _local_question(kp, qtype, difficulty, seed=seed)


# --------------------------------- 组卷参数 ---------------------------------
def build_blueprint(type_counts: dict, type_scores: dict, difficulty_ratio: dict) -> dict:
    bp = {}
    for t in QUESTION_TYPES:
        cnt = int(type_counts.get(t, DEFAULT_BLUEPRINT[t]["count"]) or 0)
        if cnt <= 0:
            continue
        bp[t] = {"count": cnt, "score": float(type_scores.get(t, DEFAULT_BLUEPRINT[t]["score"]))}
    total = sum(v["count"] * v["score"] for v in bp.values())
    ratio_sum = sum(difficulty_ratio.get(d, 0) for d in DIFFICULTIES) or 1
    ratio = {d: difficulty_ratio.get(d, 0) / ratio_sum for d in DIFFICULTIES}
    return {"types": bp, "total_score": total, "difficulty_ratio": ratio}


def _difficulty_sequence(count: int, ratio: dict) -> list[str]:
    """按难度比例把题量精确分配到三个等级，并尽量交错排列。"""
    raw = {d: count * ratio.get(d, 0) for d in DIFFICULTIES}
    base = {d: int(raw[d]) for d in DIFFICULTIES}
    rem = count - sum(base.values())
    for d in sorted(DIFFICULTIES, key=lambda x: raw[x] - base[x], reverse=True)[:max(0, rem)]:
        base[d] += 1
    # 题量足够时保证每个难度至少 1 题
    if count >= 3:
        for d in DIFFICULTIES:
            if ratio.get(d, 0) > 0 and base[d] == 0:
                donor = max(DIFFICULTIES, key=lambda x: base[x])
                if base[donor] > 1:
                    base[donor] -= 1
                    base[d] = 1
    seq: list[str] = []
    left = dict(base)
    while any(left.values()):
        d = max(DIFFICULTIES, key=lambda x: (left[x], -DIFFICULTIES.index(x)))
        seq.append(d)
        left[d] -= 1
    return seq


def plan_slots(bp: dict, target_kp: list[dict]) -> list[dict]:
    """把组卷参数拆解为 (知识点, 题型, 难度) 的细粒度题量分配矩阵。"""
    slots: list[dict] = []
    ratio = bp["difficulty_ratio"]
    for qtype, cfg in bp["types"].items():
        eligible = [kp for kp in target_kp if qtype in kp["types"]] or target_kp
        n = cfg["count"]
        for i, diff in enumerate(_difficulty_sequence(n, ratio)):
            slots.append({"type": qtype, "difficulty": diff,
                          "kp": eligible[i % len(eligible)]})
    return slots


# --------------------------------- 组卷主流程 ---------------------------------
def run_pipeline(cfg: dict) -> dict:
    started = time.time()
    grade = int(cfg.get("grade") or 3)
    semester = int(cfg.get("semester") or 1)
    provider = (cfg.get("provider") or "mock").lower()
    type_counts = cfg.get("type_counts") or {}
    type_scores = cfg.get("type_scores") or {}
    difficulty_ratio = {**DEFAULT_DIFFICULTY_RATIO, **(cfg.get("difficulty_ratio") or {})}

    codes = cfg.get("knowledge_codes") or []
    units = cfg.get("units") or []
    if units:
        target_kp = filter_points(grade=grade, semester=semester, units=units)
    elif codes:
        target_kp = filter_points(codes=codes)
    else:
        target_kp = filter_points(grade=grade, semester=semester)
    if not target_kp:
        target_kp = filter_points(grade=grade, semester=semester)
    if not target_kp:
        target_kp = filter_points(grade=grade)

    bp = build_blueprint(type_counts, type_scores, difficulty_ratio)
    if not bp["types"]:
        raise ValueError("请至少选择一种题型并设置题量")

    slots = plan_slots(bp, target_kp)
    extra_ratio = float(cfg.get("extra_ratio", 0.4))
    concurrency = int(cfg.get("concurrency", 4))

    # 1) 批量生成候选题（并发）
    tasks = []
    for idx, slot in enumerate(slots):
        kp = slot["kp"]
        # 候选题数量：需求 1 题时多生成 1 题，题量大时按比例多生成
        extra = max(1, int(round(extra_ratio)))
        for k in range(extra + 1):
            tasks.append((idx, kp, slot["type"], slot["difficulty"], k + idx * 7))

    candidates: list[dict] = []
    batch_stems: list[str] = []
    gen_started = time.time()
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futs = [pool.submit(generate_one, kp, t, d, provider, seed)
                for _, kp, t, d, seed in tasks]
        for fut in as_completed(futs):
            try:
                candidates.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                candidates.append({"error": str(exc)})
    gen_elapsed = time.time() - gen_started

    # 2) 自动校验
    verified: list[dict] = []
    rejected: list[dict] = []
    verify_on = bool(cfg.get("verify", True))
    for q in candidates:
        if not q or "error" in q:
            rejected.append({"reason": "生成失败", "question": q})
            continue
        kp = POINT_MAP.get(q.get("knowledge_code"))
        vq = validate_question(q, kp, batch_stems if verify_on else None) if verify_on else {
            **q, "checks": [], "quality": 70, "passed": True, "difficulty_estimate": q.get("difficulty")}
        if vq["passed"]:
            batch_stems.append(vq["stem"])
            verified.append(vq)
        else:
            rejected.append({"reason": "；".join(failed_reasons(vq)) or "校验未通过",
                             "question": vq})

    # 3) 题型/难度兜底：若某题型不足，用本地生成器补齐
    by_type: dict[str, list[dict]] = {t: [q for q in verified if q["type"] == t]
                                      for t in bp["types"]}
    fill_log = []
    for qtype, conf in bp["types"].items():
        need = conf["count"]
        elig = [kp for kp in target_kp if qtype in kp["types"]] or target_kp
        diff_seq = _difficulty_sequence(need, bp["difficulty_ratio"]) or ["基础"]
        guard = 0
        while len(by_type[qtype]) < need and guard < need * 3:
            guard += 1
            kp = elig[guard % len(elig)]
            diff = diff_seq[guard % len(diff_seq)]
            q = _local_question(kp, qtype, diff, seed=1000 + guard + len(by_type[qtype]))
            vq = validate_question(q, kp, [x["stem"] for x in verified])
            if vq["passed"]:
                verified.append(vq)
                by_type[qtype].append(vq)
                fill_log.append(f"{qtype} 补题 1 道（{kp['name']}）")
            else:
                fill_log.append(f"{qtype} 补题失败：{'；'.join(failed_reasons(vq))}")

    # 4) 遗传算法组卷
    ga_started = time.time()
    slot_kp_codes = sorted({s["kp"]["code"] for s in slots})
    ga = PaperGA(pool=verified, blueprint=bp["types"],
                 target_kp=slot_kp_codes,
                 difficulty_ratio=bp["difficulty_ratio"],
                 pop_size=int(cfg.get("pop_size", 40)),
                 generations=int(cfg.get("generations", 60)),
                 seed=cfg.get("seed"))
    result = ga.solve()
    ga_elapsed = time.time() - ga_started
    items = result["items"]
    if not items:
        raise ValueError(result.get("error") or "组卷失败，缺少合格候选题")

    # 5) 入库
    saved_ids: dict[str, int] = {}
    for q in items:
        key = q["stem"]
        if key not in saved_ids:
            qid = db.insert_question(q)
            saved_ids[key] = qid
            q["id"] = qid

    seq = 0
    paper_items = []
    for qtype in bp["types"]:
        for q in [x for x in items if x["type"] == qtype]:
            seq += 1
            paper_items.append({
                "question_id": saved_ids[q["stem"]],
                "section": qtype,
                "seq": seq,
                "score": bp["types"][qtype]["score"],
            })

    used_codes = {q.get("knowledge_code") for q in items}
    coverage = len(used_codes & set(slot_kp_codes)) / max(1, len(slot_kp_codes))
    diff_dist = {d: sum(1 for q in items if q.get("difficulty") == d) for d in DIFFICULTIES}
    metrics = {
        "elapsed": round(time.time() - started, 2),
        "gen_elapsed": round(gen_elapsed, 2),
        "ga_elapsed": round(ga_elapsed, 2),
        "candidates": len(candidates),
        "passed": len(verified),
        "rejected": len(rejected),
        "pass_rate": round(len(verified) / max(1, len(candidates)) * 100, 1),
        "avg_quality": round(sum(q["quality"] for q in items) / max(1, len(items)), 1),
        "coverage": round(coverage, 3),
        "difficulty_dist": diff_dist,
        "difficulty_ratio": {d: round(diff_dist[d] / max(1, len(items)), 3) for d in DIFFICULTIES},
        "target_ratio": {d: round(bp["difficulty_ratio"][d], 3) for d in DIFFICULTIES},
        "fitness": result["fitness"],
        "fitness_detail": result["detail"],
        "fitness_history": result["history"],
        "reject_samples": [r["reason"] for r in rejected[:8]],
        "fill_log": fill_log,
        "shortage": result.get("shortage", {}),
        "knowledge_used": sorted({q.get("knowledge_name", "") for q in items}),
        "provider": provider,
        "slots": len(slots),
        "stage": cfg.get("stage", ""),
        "units": units,
    }

    title = cfg.get("title") or (
        f"{GRADE_TEXT.get(grade, str(grade) + '年级')}"
        f"{'上册' if semester == 1 else '下册'}数学自动组卷")
    pid = db.insert_paper({
        "title": title, "grade": grade, "semester": semester,
        "total_score": bp["total_score"], "duration": int(cfg.get("duration", 60)),
        "config": {**cfg, "blueprint": bp}, "metrics": metrics, "provider": provider,
    }, paper_items)

    metrics["review"] = generate_review(metrics)
    paper = db.get_paper(pid)
    paper["metrics"] = metrics
    return paper


def run_pipeline_batch(cfg: dict, variants: int = 2) -> dict:
    """一次生成多套试卷（不同随机种子），用于 A/B 对比。返回 papers 列表与对比指标。"""
    variants = max(1, min(int(variants), 5))
    papers = []
    for i in range(variants):
        c = dict(cfg)
        c["seed"] = int(cfg.get("seed") or 1000) + i * 37
        c["title"] = (cfg.get("title") or "数学试卷") + f"（{chr(65 + i)}卷）"
        papers.append(run_pipeline(c))
    comp = _compare_papers(papers)
    return {"papers": papers, "comparison": comp}


def _compare_papers(papers: list[dict]) -> dict:
    rows = []
    for i, p in enumerate(papers):
        m = p.get("metrics") or {}
        rows.append({
            "name": f"{chr(65 + i)}卷",
            "id": p.get("id"),
            "coverage": round(m.get("coverage", 0) * 100, 1),
            "avg_quality": m.get("avg_quality", 0),
            "fitness": m.get("fitness", 0),
            "pass_rate": m.get("pass_rate", 0),
            "elapsed": m.get("elapsed", 0),
            "n": len(p.get("items", [])),
        })
    best = max(rows, key=lambda r: (r["coverage"], r["avg_quality"], r["fitness"]))
    return {"rows": rows, "best": best["name"]}


def generate_review(m: dict) -> dict:
    """生成试卷智能评析（亮点 / 不足 / 建议），用于前端展示。"""
    cov = m.get("coverage", 0)
    quality = m.get("avg_quality", 0)
    fitness = m.get("fitness", 0)
    pass_rate = m.get("pass_rate", 0)
    actual = m.get("difficulty_ratio") or {}
    target = m.get("target_ratio") or {}
    diff_err = sum(abs(actual.get(d, 0) - target.get(d, 0)) for d in target)

    highlights, issues, advice = [], [], []

    # 覆盖率
    if cov >= 0.8:
        highlights.append(f"知识点覆盖率 {cov * 100:.0f}%，考查范围全面")
    elif cov >= 0.55:
        highlights.append(f"知识点覆盖率 {cov * 100:.0f}%，覆盖较为充分")
    else:
        issues.append(f"知识点覆盖率仅 {cov * 100:.0f}%，部分知识点未涉及")
        advice.append("可扩大单元/知识点范围，或增加题量以提升覆盖面")

    # 难度拟合
    if diff_err <= 0.15:
        highlights.append("难度分布与设定目标高度吻合")
    elif diff_err <= 0.3:
        issues.append("难度分布与目标有一定偏差")
        advice.append("调整候选题冗余系数或遗传算法代数，可改善难度拟合")
    else:
        issues.append("难度分布偏离目标较大")
        advice.append("建议手动微调难度占比滑块，或切换学习阶段后重试")

    # 质量
    if quality >= 80:
        highlights.append(f"题目平均质量分 {quality}，整体命题质量高")
    elif quality >= 65:
        highlights.append(f"题目平均质量分 {quality}，质量良好")
    else:
        issues.append(f"平均质量分偏低（{quality}）")
        advice.append("配置大模型密钥（豆包）可显著提升题目质量与解析完整度")

    if pass_rate >= 85:
        highlights.append(f"生成校验通过率 {pass_rate}%，题目合格率高")
    else:
        issues.append(f"校验通过率 {pass_rate}%，存在一定比例不合格题")

    if fitness >= 0.85:
        highlights.append("遗传算法适应度高，多约束平衡表现优秀")

    if not highlights:
        highlights.append("试卷已生成，可在下方预览并导出")
    if not advice:
        advice.append("可尝试生成 A/B 卷对比，挑选最优版本")

    score = round(min(100, cov * 35 + quality * 0.35 + fitness * 20 +
                      max(0, 10 - diff_err * 20)), 1)
    grade = "优秀" if score >= 85 else "良好" if score >= 70 else "合格" if score >= 55 else "待改进"
    return {
        "score": score, "grade": grade,
        "highlights": highlights, "issues": issues, "advice": advice,
    }


def preview_questions(knowledge_code: str, qtype: str,
                      difficulty: str, n: int = 3, provider: str = "mock") -> list[dict]:
    """单知识点出题预览（不组卷）。"""
    kp = POINT_MAP.get(knowledge_code)
    if not kp:
        raise ValueError("知识点不存在")
    out = []
    for i in range(max(1, min(n, 10))):
        q = generate_one(kp, qtype, difficulty, provider, seed=hash((knowledge_code, i)) % 10000)
        out.append(validate_question(q, kp, [x["stem"] for x in out]))
    return out
