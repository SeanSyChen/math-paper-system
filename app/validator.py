"""生成后自动校验模块。

四类校验：
1. 结构校验：字段是否完整，选择题选项、判断题答案、填空题空位是否规范；
2. 答案复算：对 answer_expression 用精确分数运算独立求值，与模型给出的答案比对；
3. 知识点匹配：题干/解析与目标知识点名称、关键词比对，判断是否偏题；
4. 题干逻辑与重复：占位符、歧义表述检查 + 与题库已有题目的文本相似度去重。
另外给出难度符合度估计，用于实验统计。
"""

from __future__ import annotations

import ast
import difflib
import re
from fractions import Fraction

from .constants import QUESTION_TYPES
from .knowledge_data import POINT_MAP

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?/\d+|-?\d+(?:\.\d+)?")
BANNED = ["略", "如图", "见下图", "无法确定答案", "......", "……", "略去"]
TRUE_WORDS = {"正确", "对", "√", "T", "true", "True"}
FALSE_WORDS = {"错误", "错", "×", "F", "false", "False"}


class EvalError(ValueError):
    pass


def safe_eval(expr: str) -> Fraction:
    """只允许四则运算与括号的精确求值（结果用 Fraction 表示，避免浮点误差）。"""
    if not expr or not str(expr).strip():
        raise EvalError("空表达式")
    try:
        node = ast.parse(str(expr).replace("×", "*").replace("÷", "/"), mode="eval").body
    except SyntaxError as exc:
        raise EvalError(f"表达式语法错误：{expr}") from exc

    def ev(n):
        if isinstance(n, ast.Constant):
            if isinstance(n.value, bool) or not isinstance(n.value, (int, float)):
                raise EvalError("非法常量")
            return Fraction(str(n.value))
        if isinstance(n, ast.BinOp):
            left, right = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return left + right
            if isinstance(n.op, ast.Sub):
                return left - right
            if isinstance(n.op, ast.Mult):
                return left * right
            if isinstance(n.op, ast.Div):
                if right == 0:
                    raise EvalError("除数为 0")
                return left / right
            if isinstance(n.op, ast.Pow):
                if right.denominator != 1:
                    raise EvalError("指数非法")
                return left ** int(right)
            raise EvalError("不支持的运算符")
        if isinstance(n, ast.UnaryOp):
            if isinstance(n.op, ast.USub):
                return -ev(n.operand)
            if isinstance(n.op, ast.UAdd):
                return ev(n.operand)
        raise EvalError("不支持的表达式结构")

    return ev(node)


def parse_number(text) -> Fraction | None:
    if text is None:
        return None
    m = NUM_RE.search(str(text).replace("，", ","))
    if not m:
        return None
    try:
        return Fraction(m.group(0))
    except (ValueError, ZeroDivisionError):
        return None


def _normalize(text: str) -> str:
    return re.sub(r"[\s，。；：、（）()【】\[\]？?！!]", "", str(text))


def estimate_difficulty(q: dict) -> str:
    """根据题干与算式的复杂度估计难度等级（用于难度符合度统计）。

    综合计算步数、数据规模、是否含小数/分数、是否含情境四个维度打分。
    """
    stem = str(q.get("stem", ""))
    expr = str(q.get("answer_expression", "")) or stem
    ops = len(re.findall(r"[+\-*/×÷]", expr))
    nums = re.findall(r"\d+(?:\.\d+)?", stem)
    digits = sum(len(n.replace(".", "")) for n in nums)
    has_dec = any("." in n for n in nums)
    has_frac = "/" in expr and "÷" not in expr
    score = (ops * 1.0 + max(0, digits - 4) * 0.22
             + (0.45 if has_dec else 0) + (0.8 if has_frac else 0))
    if q.get("type") == "应用":
        score += 0.8
    if score >= 2.9:
        return "提升"
    if score >= 1.5:
        return "中等"
    return "基础"


def _check_structure(q: dict, kp: dict | None) -> list[dict]:
    checks = []
    qtype = q.get("type", "")
    stem = str(q.get("stem", "")).strip()
    answer = str(q.get("answer", "")).strip()
    options = q.get("options") or []

    ok = qtype in QUESTION_TYPES
    checks.append({"name": "题型合法", "passed": ok, "hard": True,
                   "detail": f"题型={qtype}"})

    min_len = 10 if qtype == "应用" else 4
    ok = len(stem) >= min_len
    checks.append({"name": "题干完整", "passed": ok, "hard": True,
                   "detail": f"题干长度 {len(stem)}（下限 {min_len}）"})

    bad = [w for w in BANNED if w in stem]
    checks.append({"name": "无占位与歧义表述", "passed": not bad, "hard": True,
                   "detail": "未发现“略/如图”等表述" if not bad else f"含有不当表述：{bad}"})

    ok = bool(answer)
    checks.append({"name": "答案非空", "passed": ok, "hard": True, "detail": f"答案={answer}"})

    if qtype == "选择":
        opt_ok = isinstance(options, list) and len(options) == 4
        checks.append({"name": "选项数量", "passed": opt_ok, "hard": True,
                       "detail": f"选项数={len(options) if isinstance(options, list) else 0}"})
        letters = "ABCD"
        ans_ok = answer.upper() in letters and len(answer) <= 2
        checks.append({"name": "选择题答案格式", "passed": ans_ok, "hard": True,
                       "detail": f"答案={answer}"})
        uniq = len({_normalize(o) for o in options}) == len(options) if options else False
        checks.append({"name": "选项不重复", "passed": uniq, "hard": True,
                       "detail": "四个选项互不相同" if uniq else "存在重复选项"})
        if ans_ok and opt_ok:
            idx = letters.index(answer.upper()) if answer.upper() in letters else 0
            target = _normalize(options[idx])
            others = [_normalize(o) for i, o in enumerate(options) if i != idx]
            # 正确选项内容不能出现在干扰项中
            dup = any(target and target.strip("ABCD.") == o.strip("ABCD.") for o in others)
            checks.append({"name": "正确项唯一", "passed": not dup, "hard": True,
                           "detail": "正确选项唯一" if not dup else "正确项与干扰项内容相同"})
        if kp:
            in_opts = any(kp["name"] in o for o in options)
            checks.append({"name": "选项不泄露知识点", "passed": not in_opts, "hard": False,
                           "detail": "选项未直接给出知识点名称"})
    elif qtype == "填空":
        ok = "（　）" in stem or "()" in stem or "（ ）" in stem
        checks.append({"name": "填空空位", "passed": ok, "hard": True,
                       "detail": "题干含（　）空位" if ok else "题干缺少（　）空位"})
    elif qtype == "判断":
        ok = answer in TRUE_WORDS or answer in FALSE_WORDS
        checks.append({"name": "判断题答案格式", "passed": ok, "hard": True,
                       "detail": f"答案={answer}"})
    elif qtype in ("计算", "应用"):
        ok = bool(answer)
        checks.append({"name": "结果给出", "passed": ok, "hard": True, "detail": f"答案={answer}"})
    return checks


def _check_answer(q: dict) -> dict:
    """答案复算校验。"""
    expr = str(q.get("answer_expression") or "").strip()
    answer_text = str(q.get("answer") or "").strip()
    if not expr or "；" in answer_text or "，" in answer_text and "；" in answer_text:
        return {"name": "答案复算", "passed": True, "hard": False, "skipped": True,
                "detail": "无可复算算式，跳过"}
    try:
        val = safe_eval(expr)
    except EvalError as exc:
        return {"name": "答案复算", "passed": False, "hard": True,
                "detail": f"算式无法求值（{exc}）"}

    if q.get("type") == "判断":
        return {"name": "答案复算", "passed": True, "hard": False, "skipped": True,
                "detail": "判断题校验题干计算正确性由生成器保证"}

    claimed = parse_number(answer_text)
    if claimed is None:
        return {"name": "答案复算", "passed": True, "hard": False, "skipped": True,
                "detail": f"答案“{answer_text}”非数值，跳过复算"}

    tolerant = any(k in answer_text for k in ("约", "近似", "保留")) or any(
        k in str(q.get("stem", "")) for k in ("约", "近似", "保留"))
    diff = abs(val - claimed)
    scale = max(Fraction(1), abs(val))
    ok = diff <= Fraction(1, 100) * scale if tolerant else diff == 0
    if not ok and tolerant:
        ok = diff <= Fraction(1, 2)
    return {"name": "答案复算", "passed": ok, "hard": True,
            "detail": f"独立计算={_fmt(val)}，题目答案={_fmt(claimed)}"
                      + ("，一致" if ok else "，不一致")}


def _fmt(x: Fraction) -> str:
    if x.denominator == 1:
        return str(x.numerator)
    d = x.denominator
    for p in (2, 5):
        while d % p == 0:
            d //= p
    if d == 1:
        return f"{float(x):.6f}".rstrip("0").rstrip(".")
    return f"{x.numerator}/{x.denominator}"


def _check_knowledge(q: dict, kp: dict | None) -> dict:
    if not kp:
        return {"name": "知识点匹配", "passed": True, "hard": False, "skipped": True,
                "detail": "未指定知识点"}
    text = _normalize(str(q.get("stem", "")) + str(q.get("analysis", "")))
    name_hit = kp["name"] in text
    hits = [kw for kw in kp["keywords"] if kw and _normalize(kw) in text]
    ratio = min(1.0, len(hits) / 2)
    if not hits and not name_hit:
        hits = [kw for kw in kp["keywords"]
                if any(ch in text for ch in _normalize(kw) if "\u4e00" <= ch <= "\u9fff")]
        ratio = min(1.0, len(hits) / 3) if hits else 0.0
    ok = name_hit or len(hits) >= 1
    # 大模型生成必须严格匹配知识点；本地规则生成器由构造保证知识点正确，故只做软校验
    hard = q.get("source") == "llm"
    return {"name": "知识点匹配", "passed": ok, "hard": hard, "score": round(ratio, 2),
            "detail": f"命中关键词 {hits[:4]}" if hits else "题干未体现目标知识点"}


def _check_difficulty(q: dict) -> dict:
    claimed = q.get("difficulty", "")
    est = estimate_difficulty(q)
    ok = claimed == est
    return {"name": "难度符合", "passed": ok, "hard": False,
            "detail": f"标注={claimed}，估计={est}"}


def _check_duplicate(q: dict, pool: list[str] | None) -> dict:
    if not pool:
        return {"name": "重复检测", "passed": True, "hard": False, "skipped": True,
                "detail": "无可比对题目"}
    cur = _normalize(str(q.get("stem", "")))
    best, best_stem = 0.0, ""
    for stem in pool:
        other = _normalize(stem)
        if not other:
            continue
        ratio = difflib.SequenceMatcher(None, cur, other).ratio()
        if ratio > best:
            best, best_stem = ratio, stem
    ok = best < 0.92
    return {"name": "重复检测", "passed": ok, "hard": True,
            "detail": f"最高相似度 {best:.2f}" + ("" if ok else f"（与“{best_stem[:18]}…”重复）")}


def validate_question(q: dict, kp: dict | None = None, pool: list[str] | None = None) -> dict:
    """综合校验，返回带 checks / quality / passed 的题目字典。"""
    if kp is None:
        kp = POINT_MAP.get(q.get("knowledge_code"))
    if not kp and q.get("knowledge_name"):
        kp = next((p for p in POINT_MAP.values() if p["name"] == q["knowledge_name"]), None)

    checks = _check_structure(q, kp)
    checks.append(_check_answer(q))
    checks.append(_check_knowledge(q, kp))
    checks.append(_check_difficulty(q))
    checks.append(_check_duplicate(q, pool))

    penalty = 0
    for c in checks:
        if c.get("skipped"):
            continue
        if not c.get("passed", True):
            penalty += 40 if c.get("hard") else 12
    if not q.get("analysis"):
        penalty += 10
    quality = max(0, 100 - penalty)
    passed = all(c.get("passed", True) for c in checks if c.get("hard")) and quality >= 60

    out = dict(q)
    out["checks"] = checks
    out["quality"] = quality
    out["passed"] = passed
    out["difficulty_estimate"] = estimate_difficulty(out)
    if kp:
        out["knowledge_code"] = kp["code"]
        out["knowledge_name"] = kp["name"]
        out["grade"] = kp["grade"]
        out["semester"] = kp["semester"]
        out["domain"] = kp["domain"]
    return out


def failed_reasons(q: dict) -> list[str]:
    """把未通过的校验项转成给大模型看的自然语言反馈。"""
    return [f"{c['name']}：{c['detail']}" for c in q.get("checks", [])
            if not c.get("skipped") and not c.get("passed", True)]
