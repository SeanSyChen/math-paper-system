"""自然语言需求解析：把一句话描述转成组卷参数（创新点：一句话智能组卷）。

优先用本地规则解析（无需 API Key 也能用），可选大模型增强解析鲁棒性。
解析结果带 explain 说明，前端可展示并允许用户二次修正。
"""

from __future__ import annotations

import re

from .constants import DEFAULT_BLUEPRINT, DEFAULT_DIFFICULTY_RATIO, QUESTION_TYPES, STAGES
from .knowledge_data import list_units

_GRADE_NUM = {"三": 3, "四": 4, "五": 5, "六": 6, "3": 3, "4": 4, "5": 5, "6": 6}
_STAGE_WORDS = {
    "初学": ["初学", "新授", "新学", "入门", "基础检测", "达标"],
    "复习": ["复习", "巩固", "练习", "阶段复习", "单元复习", "期中", "期末"],
    "深入": ["深入", "拓展", "提升", "思维", "奥数", "拔高", "竞赛", "挑战"],
}
_TYPE_WORDS = {
    "选择": ["选择题", "选择", "单选", "多选"],
    "填空": ["填空题", "填空"],
    "判断": ["判断题", "判断", "对错"],
    "计算": ["计算题", "计算", "口算", "竖式", "脱式"],
    "应用": ["应用题", "应用", "解决问题", "解决问题的"],
}
_DIFF_WORDS = {
    "基础": ["简单", "基础", "容易", "入门"],
    "中等": ["中等", "适中", "一般"],
    "提升": ["难", "较难", "提升", "拓展", "拔高"],
}

_STAGE_DEFAULT = "复习"


def _match_stage(text: str) -> str | None:
    hits = []
    for stage, words in _STAGE_WORDS.items():
        if any(w in text for w in words):
            hits.append(stage)
    # 冲突时按「深入 > 初学 > 复习」优先级（出现更具体的需求优先）
    for s in ("深入", "初学", "复习"):
        if s in hits:
            return s
    return None


def _match_grade(text: str) -> int | None:
    m = re.search(r"([三四五六3-6])\s*年级", text)
    if m:
        return _GRADE_NUM.get(m.group(1))
    return None


def _match_semester(text: str) -> int | None:
    if "下册" in text or "下学期" in text:
        return 2
    if "上册" in text or "上学期" in text:
        return 1
    return None


def _match_units(text: str, grade: int | None, semester: int | None) -> list[str]:
    units = list_units(grade=grade, semester=semester)
    matched: list[str] = []
    for u in units:
        name = u["unit"]
        # 双向包含：单元名出现在描述里，或描述中的关键词命中单元名
        if name and name in text:
            matched.append(name)
            continue
        # 去掉括号内容做宽松匹配，如 "分数乘法（一）" → "分数乘法"
        core = re.sub(r"[（(].*?[)）]", "", name).strip()
        if core and len(core) >= 2 and core in text:
            matched.append(name)
    # 去重保序
    return list(dict.fromkeys(matched))


def _match_type_bias(text: str) -> dict[str, float]:
    """根据描述中的题型侧重词调整系数（如「侧重应用题」「多一些计算题」）。"""
    bias = {t: 1.0 for t in QUESTION_TYPES}
    # 先找整体倾向句
    emphasize = any(w in text for w in ["侧重", "偏重", "重点", "多一些", "多点", "增加"])
    weaken = any(w in text for w in ["少一些", "少点", "减少", "不要", "去掉"])
    for t, words in _TYPE_WORDS.items():
        hit = any(w in text for w in words)
        if hit:
            bias[t] = 1.5 if emphasize else 1.2
    # 「不要 X 题」减弱
    for t, words in _TYPE_WORDS.items():
        for w in words:
            if ("不" + w) in text or ("去掉" + w) in text or ("不要" + w) in text:
                bias[t] *= 0.4
    if weaken and not emphasize:
        for t in bias:
            bias[t] = max(0.4, bias[t] - 0.2)
    return bias


def _match_difficulty_tilt(text: str) -> dict[str, float]:
    """识别难度倾向，在阶段基础上再微调。"""
    tilt = {"基础": 0.0, "中等": 0.0, "提升": 0.0}
    for d, words in _DIFF_WORDS.items():
        for w in words:
            if w in text:
                tilt[d] += 0.15
    # 「偏上/偏难」整体右移
    if any(w in text for w in ["偏上", "偏难", "较难", "提高难度"]):
        tilt["提升"] += 0.15
        tilt["基础"] -= 0.1
    if any(w in text for w in ["偏下", "偏易", "降低难度"]):
        tilt["基础"] += 0.15
        tilt["提升"] -= 0.1
    return tilt


def _match_number(text: str, pattern: str, default: int) -> int:
    m = re.search(pattern, text)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return default
    return default


def _apply_bias_counts(bias: dict[str, float], total: int) -> dict[str, int]:
    """按题型侧重系数分配总题量，返回各题型题量。"""
    weights = {t: max(0.1, bias.get(t, 1.0)) * DEFAULT_BLUEPRINT[t]["count"]
               for t in QUESTION_TYPES}
    wsum = sum(weights.values()) or 1
    raw = {t: total * weights[t] / wsum for t in QUESTION_TYPES}
    counts = {t: int(raw[t]) for t in QUESTION_TYPES}
    # 把余数按小数部分补给最大的，保证总和 == total
    rem = total - sum(counts.values())
    order = sorted(QUESTION_TYPES, key=lambda t: raw[t] - counts[t], reverse=True)
    for i in range(max(0, rem)):
        counts[order[i % len(order)]] += 1
    return {t: max(0, counts[t]) for t in QUESTION_TYPES}


def _normalize_ratio(ratio: dict) -> dict:
    s = sum(max(0.0, ratio.get(d, 0.0)) for d in DEFAULT_DIFFICULTY_RATIO) or 1.0
    return {d: round(max(0.0, ratio.get(d, 0.0)) / s, 3) for d in DEFAULT_DIFFICULTY_RATIO}


def parse_intent(text: str, provider: str = "mock") -> dict:
    """把一句话需求解析为组卷参数。返回 payload + explain。"""
    text = (text or "").strip()
    explain: list[str] = []
    payload: dict = {
        "title": "",
        "grade": 5, "semester": 1,
        "stage": _STAGE_DEFAULT,
        "units": [], "knowledge_codes": [],
        "type_counts": {t: v["count"] for t, v in DEFAULT_BLUEPRINT.items()},
        "type_scores": {t: v["score"] for t, v in DEFAULT_BLUEPRINT.items()},
        "difficulty_ratio": dict(DEFAULT_DIFFICULTY_RATIO),
        "duration": 60,
    }

    if not text:
        explain.append("未输入描述，使用默认参数（五年级上册复习卷）")
        return {"payload": payload, "explain": explain, "raw": text}

    grade = _match_grade(text)
    if grade:
        payload["grade"] = grade
        explain.append(f"识别到年级：{grade} 年级")
    else:
        explain.append("未识别到年级，默认 5 年级")

    sem = _match_semester(text)
    if sem:
        payload["semester"] = sem
        explain.append(f"识别到学期：{'上册' if sem == 1 else '下册'}")
    else:
        explain.append("未识别到学期，默认上册")

    stage = _match_stage(text) or _STAGE_DEFAULT
    payload["stage"] = stage
    st_cfg = STAGES[stage]
    payload["difficulty_ratio"] = dict(st_cfg["ratio"])
    explain.append(f"学习阶段：{stage}（{st_cfg['desc']}）")

    units = _match_units(text, payload["grade"], payload["semester"])
    if units:
        payload["units"] = units
        # 展开为 knowledge_codes（组卷时优先用 units）
        all_units = list_units(grade=payload["grade"], semester=payload["semester"])
        sel = {u["unit"] for u in all_units if u["unit"] in units}
        codes: list[str] = []
        for u in all_units:
            if u["unit"] in sel:
                codes.extend(u["codes"])
        payload["knowledge_codes"] = codes
        explain.append(f"识别到单元范围：{'、'.join(units)}（共 {len(codes)} 个知识点）")
    else:
        explain.append("未识别到具体单元，默认覆盖整册知识点")

    # 题型侧重
    bias = _match_type_bias(text)
    if any(abs(v - 1.0) > 0.01 for v in bias.values()):
        total_q = _match_number(text, r"(\d+)\s*道?题", sum(DEFAULT_BLUEPRINT[t]["count"]
                                                             for t in QUESTION_TYPES))
        counts = _apply_bias_counts(bias, total_q)
        payload["type_counts"] = counts
        explain.append("识别到题型侧重：" + "、".join(
            f"{t}{'+' if bias[t] > 1 else '-'}" for t in QUESTION_TYPES if abs(bias[t] - 1) > 0.01))

    # 难度微调（在阶段基础上）
    tilt = _match_difficulty_tilt(text)
    if any(v != 0 for v in tilt.values()):
        ratio = {d: payload["difficulty_ratio"][d] + tilt[d] for d in DEFAULT_DIFFICULTY_RATIO}
        payload["difficulty_ratio"] = _normalize_ratio(ratio)
        explain.append("根据描述微调难度分布")

    # 题量/时长/总分
    n = _match_number(text, r"(\d+)\s*道?题", 0)
    if n:
        payload["type_counts"] = _apply_bias_counts(
            bias if any(abs(v - 1) > 0.01 for v in bias.values())
            else {t: 1.0 for t in QUESTION_TYPES}, n)
        explain.append(f"题量：{n} 道")
    dur = _match_number(text, r"(\d+)\s*分钟", 0)
    if dur:
        payload["duration"] = dur
        explain.append(f"时长：{dur} 分钟")

    # 试卷标题建议
    payload["title"] = _suggest_title(payload)
    return {"payload": payload, "explain": explain, "raw": text}


def _suggest_title(p: dict) -> str:
    from .knowledge_data import GRADE_TEXT, TERM_TEXT
    head = f"{GRADE_TEXT.get(p['grade'], str(p['grade']) + '年级')}" \
           f"{TERM_TEXT.get(p['semester'], '上册')}"
    unit_part = f"「{p['units'][0]}」" if p.get("units") else ""
    return f"{head}{unit_part}数学{p['stage']}卷"
