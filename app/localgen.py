"""本地规则试题生成器。

作用有两个：
1. 在未配置大模型密钥时作为兜底，保证系统全流程可演示、可测试；
2. 作为混合组卷的基线，用于对比大模型生成效果。

设计思路：先按知识点所属"数值生成族"造出一个可精确计算的事实（算式 + 精确答案），
再按题型把同一事实包装成选择、填空、判断、计算、应用题，保证答案严格正确。
"""

from __future__ import annotations

import math
import random
from fractions import Fraction

from .constants import TYPE_EN


def fmt(x: Fraction | int | float) -> str:
    """把数值格式化为小学试卷常用写法。"""
    fr = x if isinstance(x, Fraction) else Fraction(str(x))
    if fr.denominator == 1:
        return str(fr.numerator)
    d = fr.denominator
    for p in (2, 5):
        while d % p == 0:
            d //= p
    if d == 1:
        s = f"{float(fr):.6f}".rstrip("0").rstrip(".")
        return s if s not in ("", "-0") else "0"
    return f"{fr.numerator}/{fr.denominator}"


def dec(value: float, places: int) -> Fraction:
    return Fraction(f"{value:.{places}f}")


class LocalGenerator:
    """规则化命题器。"""

    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)

    # ----------------------------- 对外接口 -----------------------------
    def generate(self, kp: dict, qtype: str, difficulty: str = "基础") -> dict:
        family = kp.get("family", "int:add")
        handler = getattr(self, "_f_" + family.replace(":", "_"), self._f_generic)
        fact = handler(difficulty)
        return self._render(fact, qtype, kp, difficulty)

    # ----------------------------- 工具 -----------------------------
    def _i(self, lo: int, hi: int) -> int:
        return self.rng.randint(lo, hi)

    def _d(self, lo: float, hi: float, places: int) -> Fraction:
        return dec(self.rng.uniform(lo, hi), places)

    def _distractors(self, ans: Fraction, n: int = 3, unit: str = "") -> list[str]:
        if not isinstance(ans, Fraction):
            try:
                ans = Fraction(str(ans))
            except (ValueError, ZeroDivisionError):
                return []
        cands = [ans * 10, ans / 10, ans + 1, ans - 1, ans * 100, ans + 10, ans - 10,
                 ans * 2, ans / 2, ans + 0.1]
        out: list[str] = []
        for c in cands:
            if c <= 0 or c == ans:
                continue
            s = fmt(c) + unit
            if s not in out and s != fmt(ans) + unit:
                out.append(s)
            if len(out) == n:
                break
        while len(out) < n:
            out.append(fmt(ans + len(out) + 2) + unit)
        return out[:n]

    def _render(self, fact: dict, qtype: str, kp: dict, difficulty: str) -> dict:
        ans = fact["answer"]
        unit = fact.get("unit", "")
        display = fact.get("display", "")
        analysis = fact.get("analysis", "")
        q = {
            "type": qtype,
            "stem": "",
            "options": [],
            "answer": "",
            "analysis": analysis,
            "knowledge_code": kp["code"],
            "knowledge_name": kp["name"],
            "difficulty": difficulty,
            "grade": kp["grade"],
            "semester": kp["semester"],
            "domain": kp["domain"],
            "answer_expression": fact.get("expr", ""),
            "source": "local",
            "provider": "local",
            "score": 2,
        }

        if qtype == "计算" and display:
            q["stem"] = fact.get("calc_stem") or f"计算：{display}"
            q["answer"] = fmt(ans)
        elif qtype == "填空":
            q["stem"] = fact.get("fill_stem") or f"{display} = （　）"
            q["answer"] = fact.get("answer_text") or fmt(ans)
        elif qtype == "选择":
            correct = fact.get("answer_text") or (fmt(ans) + unit)
            opts = [o for o in (fact.get("choices") or []) if o != correct]
            for d in self._distractors(ans, 4, unit):
                if d != correct and d not in opts:
                    opts.append(d)
            while len(opts) < 3:
                opts.append(fmt(ans + len(opts) + 3) + unit)
            opts = opts[:3] + [correct]
            self.rng.shuffle(opts)
            letters = "ABCD"
            q["options"] = [f"{letters[i]}. {o}" for i, o in enumerate(opts)]
            q["stem"] = (fact.get("choice_stem") or fact.get("fill_stem")
                         or f"{display} = （　）")
            q["answer"] = letters[opts.index(correct)]
            q["answer_expression"] = fact.get("expr", "")
        elif qtype == "判断":
            if fact.get("judge_true"):
                is_true = self.rng.random() < 0.5
                if is_true:
                    q["stem"] = fact["judge_true"] + "（　）"
                    q["answer"] = "正确"
                    q["analysis"] = fact.get("analysis", "")
                    q["answer_expression"] = ""
                else:
                    q["stem"] = (fact.get("judge_false") or fact["judge_true"]) + "（　）"
                    q["answer"] = "错误"
                    q["analysis"] = fact.get("judge_false_analysis", "该说法与正确结论不符。")
                    q["answer_expression"] = ""
            else:
                is_true = self.rng.random() < 0.5
                wrong = self._distractors(ans, 1, unit)[0]
                value = fmt(ans) + unit if is_true else wrong
                q["stem"] = f"{display} = {value}。（　）"
                q["answer"] = "正确" if is_true else "错误"
                q["answer_expression"] = fact.get("expr", "")
        elif qtype == "应用":
            word = fact.get("word")
            if not word:
                base = str(fact.get("fill_stem") or display).replace("（　）", "______")
                word = f"{base}请把答案写在横线上，并简要说明你的想法。"
            q["stem"] = word
            q["answer"] = fact.get("word_answer") or (fmt(ans) + unit)
            q["analysis"] = fact.get("word_analysis") or analysis
            q["answer_expression"] = fact.get("word_expr") or fact.get("expr", "")
        else:
            q["stem"] = fact.get("fill_stem") or fact.get("word") or display
            q["answer"] = fmt(ans) + unit

        if not q["analysis"]:
            q["analysis"] = f"由计算可得结果为 {fmt(ans)}{unit}。"
        return q

    # ----------------------------- 整数运算 -----------------------------
    def _f_int_add(self, lv):
        if lv == "基础":
            a, b = self._i(23, 89), self._i(15, 79)
        elif lv == "中等":
            a, b = self._i(120, 480), self._i(130, 560)
        else:
            a, b, c = self._i(120, 480), self._i(130, 560), self._i(90, 380)
            return {"display": f"{a} + {b} - {c}", "expr": f"{a}+{b}-{c}",
                    "answer": Fraction(a + b - c),
                    "analysis": f"先算 {a}+{b}={a + b}，再算 {a + b}-{c}={a + b - c}。",
                    "word": f"学校图书角原有 {a} 本书，又买来 {b} 本，借出 {c} 本，现在还有多少本？",
                    "unit": "本", "word_answer": f"{a + b - c}本"}
        ans = a + b
        return {"display": f"{a} + {b}", "expr": f"{a}+{b}", "answer": Fraction(ans),
                "analysis": f"{a}+{b}={ans}。",
                "word": f"小明有 {a} 张卡片，妈妈又给了他 {b} 张，现在一共有多少张？",
                "unit": "张", "word_answer": f"{ans}张",
                "word_expr": f"{a}+{b}"}

    def _f_int_sub(self, lv):
        if lv == "基础":
            a, b = self._i(56, 99), self._i(11, 45)
        elif lv == "中等":
            a, b = self._i(320, 880), self._i(120, 300)
        else:
            a, b = self._i(620, 980), self._i(180, 420)
            if b > a:
                a, b = b, a
        ans = a - b
        return {"display": f"{a} - {b}", "expr": f"{a}-{b}", "answer": Fraction(ans),
                "analysis": f"{a}-{b}={ans}。",
                "word": f"停车场有 {a} 辆车，开走了 {b} 辆，还剩多少辆？",
                "unit": "辆", "word_answer": f"{ans}辆"}

    def _f_int_mul(self, lv):
        if lv == "基础":
            a, b = self._i(12, 39), self._i(3, 9)
        elif lv == "中等":
            a, b = self._i(105, 480), self._i(12, 48)
        else:
            a, b, c = self._i(12, 36), self._i(15, 45), self._i(2, 8)
            ans = a * b * c
            return {"display": f"{a} × {b} × {c}", "expr": f"{a}*{b}*{c}",
                    "answer": Fraction(ans),
                    "analysis": f"先算 {a}×{b}={a * b}，再算 {a * b}×{c}={ans}。",
                    "word": f"每箱牛奶有 {a} 盒，{b} 箱装一车，{c} 车一共有多少盒？",
                    "unit": "盒", "word_answer": f"{ans}盒"}
        ans = a * b
        return {"display": f"{a} × {b}", "expr": f"{a}*{b}", "answer": Fraction(ans),
                "analysis": f"{a}×{b}={ans}。",
                "word": f"每盒铅笔 {a} 支，买 {b} 盒一共有多少支？",
                "unit": "支", "word_answer": f"{ans}支"}

    def _f_int_div(self, lv):
        if lv == "基础":
            b, q = self._i(3, 9), self._i(12, 35)
        elif lv == "中等":
            b, q = self._i(6, 19), self._i(21, 60)
        else:
            b, q = self._i(12, 40), self._i(31, 90)
        a = b * q
        return {"display": f"{a} ÷ {b}", "expr": f"{a}/{b}", "answer": Fraction(q),
                "analysis": f"{a}÷{b}={q}。",
                "word": f"{a} 个苹果平均分给 {b} 个小朋友，每人分到多少个？",
                "unit": "个", "word_answer": f"{q}个",
                "judge_true": f"{a}÷{b} 的商是 {q}",
                "judge_false": f"{a}÷{b} 的商是 {q + 1}"}

    def _f_int_mixed(self, lv):
        a, b, c = self._i(12, 40), self._i(5, 19), self._i(4, 12)
        if lv == "基础":
            ans = a + b * c
            return {"display": f"{a} + {b} × {c}", "expr": f"{a}+{b}*{c}",
                    "answer": Fraction(ans),
                    "analysis": f"先算乘法 {b}×{c}={b * c}，再算加法 {a}+{b * c}={ans}。",
                    "word": f"买 {b} 支笔，每支 {c} 元，再买一个 {a} 元的笔记本，一共花多少元？",
                    "unit": "元", "word_answer": f"{ans}元"}
        if lv == "中等":
            ans = (a + b) * c
            return {"display": f"({a} + {b}) × {c}", "expr": f"({a}+{b})*{c}",
                    "answer": Fraction(ans),
                    "analysis": f"先算括号 {a}+{b}={a + b}，再算 {a + b}×{c}={ans}。",
                    "word": f"每箱有 {a} 个红球和 {b} 个白球，{c} 箱一共有多少个球？",
                    "unit": "个", "word_answer": f"{ans}个"}
        ans = (a + b) * c - b
        return {"display": f"({a} + {b}) × {c} - {b}", "expr": f"({a}+{b})*{c}-{b}",
                "answer": Fraction(ans),
                "analysis": f"先算括号得 {a + b}，乘 {c} 得 {(a + b) * c}，再减 {b} 得 {ans}。",
                "word": f"每盒装 {a} 个红球和 {b} 个白球，{c} 盒共多少个球？送出 {b} 个后还剩多少个？",
                "unit": "个", "word_answer": f"{ans}个"}

    def _f_int_law(self, lv):
        a = self._i(25, 125)
        b, c = self._i(2, 19), self._i(2, 19)
        if lv == "基础":
            ans = a * b + a * c
            return {"display": f"{a} × {b} + {a} × {c}", "expr": f"{a}*{b}+{a}*{c}",
                    "answer": Fraction(ans),
                    "analysis": f"逆用乘法分配律：{a}×({b}+{c})={a}×{b + c}={ans}。",
                    "word": f"每张桌子 {a} 元，学校买了 {b} 张桌子和 {c} 把同样价格的椅子，一共花多少元？",
                    "unit": "元", "word_answer": f"{ans}元"}
        if lv == "中等":
            ans = a * b + a * c
            return {"display": f"{a} × {b} + {a} × {c}", "expr": f"{a}*{b}+{a}*{c}",
                    "answer": Fraction(ans),
                    "analysis": f"用乘法分配律简算：{a}×({b}+{c})={ans}。",
                    "word": f"一个书架每层放 {b} 本书，另一个书架每层放 {c} 本书，都是 {a} 层，一共放多少本？",
                    "unit": "本", "word_answer": f"{ans}本"}
        ans = a * 4 * 25
        return {"display": f"{a} × 4 × 25", "expr": f"{a}*4*25", "answer": Fraction(ans),
                "analysis": f"用乘法结合律：4×25=100，{a}×100={ans}。",
                "word": f"每箱有 {a} 袋牛奶，每袋 4 元，买 25 箱一共多少元？",
                "unit": "元", "word_answer": f"{ans}元"}

    def _f_money(self, lv):
        if lv == "基础":
            p, n = self._i(3, 15), self._i(3, 12)
        elif lv == "中等":
            p, n = self._i(12, 68), self._i(11, 35)
        else:
            p, n = self._i(105, 480), self._i(12, 45)
        ans = p * n
        return {"display": f"{p} × {n}", "expr": f"{p}*{n}", "answer": Fraction(ans),
                "unit": "元",
                "analysis": f"总价=单价×数量，{p}×{n}={ans}（元）。",
                "word": f"每本练习本 {p} 元，买 {n} 本一共需要多少元？",
                "word_answer": f"{ans}元"}

    # ----------------------------- 小数 -----------------------------
    def _f_dec_basic(self, lv):
        if lv == "基础":
            a, b = self._d(0.1, 9.9, 1), self.rng.choice([10, 100])
            ans = a * b
            return {"display": f"{fmt(a)} × {b}", "expr": f"{fmt(a)}*{b}",
                    "answer": ans,
                    "analysis": f"{fmt(a)}×{b}={fmt(ans)}。",
                    "fill_stem": f"把 {fmt(a)} 扩大到原来的 {b} 倍是（　）。",
                    "word": f"每千克水果 {fmt(a)} 元，买 {b} 千克需要多少元？",
                    "unit": "元", "word_answer": f"{fmt(ans)}元"}
        if lv == "中等":
            a = self._d(0.01, 0.99, 2)
            m = int(a * 100)
            return {"display": f"{fmt(a)} ÷ 0.01", "expr": f"{fmt(a)}/0.01",
                    "answer": Fraction(m),
                    "analysis": f"{fmt(a)} 里面有 {m} 个 0.01。",
                    "fill_stem": f"{fmt(a)} 里面有（　）个 0.01。",
                    "word": f"一支铅笔 {fmt(a)} 元，也就是多少分？",
                    "unit": "分", "word_answer": f"{m}分"}
        a = self._d(1.01, 9.99, 2)
        ans = a * 100
        return {"display": f"{fmt(a)} × 100", "expr": f"{fmt(a)}*100", "answer": ans,
                "analysis": f"小数点向右移动两位，{fmt(a)}×100={fmt(ans)}。",
                "fill_stem": f"把 {fmt(a)} 的小数点向右移动两位是（　）。",
                "word": f"1 千克大豆含蛋白质 {fmt(a)} 千克，100 千克大豆含蛋白质多少千克？",
                "unit": "千克", "word_answer": f"{fmt(ans)}千克"}

    def _f_dec_add(self, lv):
        if lv == "基础":
            a, b = self._d(1.1, 9.9, 1), self._d(0.1, 8.9, 1)
        elif lv == "中等":
            a, b = self._d(1.05, 39.99, 2), self._d(0.11, 19.99, 2)
        else:
            a, b, c = self._d(1.05, 39.99, 2), self._d(0.11, 19.99, 2), self._d(0.5, 9.9, 1)
            ans = a + b + c
            return {"display": f"{fmt(a)} + {fmt(b)} + {fmt(c)}",
                    "expr": f"{fmt(a)}+{fmt(b)}+{fmt(c)}", "answer": ans,
                    "analysis": f"小数点对齐相加：{fmt(a)}+{fmt(b)}={fmt(a + b)}，再加 {fmt(c)} 得 {fmt(ans)}。",
                    "word": f"小红有 {fmt(a)} 元，妈妈又给了 {fmt(b)} 元，买文具花了 {fmt(c)} 元，还剩多少元？",
                    "unit": "元", "word_answer": f"{fmt(ans)}元"}
        ans = a + b
        return {"display": f"{fmt(a)} + {fmt(b)}", "expr": f"{fmt(a)}+{fmt(b)}",
                "answer": ans,
                "analysis": f"小数点对齐，{fmt(a)}+{fmt(b)}={fmt(ans)}。",
                "word": f"一本故事书 {fmt(a)} 元，一本漫画书 {fmt(b)} 元，两本一共多少元？",
                "unit": "元", "word_answer": f"{fmt(ans)}元"}

    def _f_dec_sub(self, lv):
        if lv == "基础":
            a, b = self._d(2.1, 9.9, 1), self._d(0.1, 1.9, 1)
        elif lv == "中等":
            a, b = self._d(10.05, 59.99, 2), self._d(0.51, 9.99, 2)
        else:
            a, b = self._d(20.05, 99.99, 2), self._d(1.51, 19.99, 2)
        if b > a:
            a, b = b, a
        ans = a - b
        return {"display": f"{fmt(a)} - {fmt(b)}", "expr": f"{fmt(a)}-{fmt(b)}",
                "answer": ans,
                "analysis": f"小数点对齐，{fmt(a)}-{fmt(b)}={fmt(ans)}。",
                "word": f"一根跳绳长 {fmt(a)} 米，另一根长 {fmt(b)} 米，长的那根比短的长多少米？",
                "unit": "米", "word_answer": f"{fmt(ans)}米"}

    def _f_dec_mul(self, lv):
        if lv == "基础":
            a, b = self._d(1.1, 9.9, 1), self._d(1.1, 9.9, 1)
        elif lv == "中等":
            a, b = self._d(1.05, 49.99, 2), self._d(0.11, 9.99, 2)
        else:
            a, b = self._d(10.5, 199.9, 2), self._d(0.15, 9.9, 2)
        ans = a * b
        return {"display": f"{fmt(a)} × {fmt(b)}", "expr": f"{fmt(a)}*{fmt(b)}",
                "answer": ans,
                "analysis": f"先按整数乘法计算，再点小数点：{fmt(a)}×{fmt(b)}={fmt(ans)}。",
                "word": f"每千克苹果 {fmt(a)} 元，妈妈买了 {fmt(b)} 千克，一共需要多少元？",
                "unit": "元", "word_answer": f"{fmt(ans)}元"}

    def _f_dec_div(self, lv):
        if lv == "基础":
            b, q = self._d(1.1, 9.9, 1), self._d(1.1, 9.9, 1)
        elif lv == "中等":
            b, q = self._d(0.11, 9.99, 2), self._d(1.05, 29.9, 2)
        else:
            b, q = self._d(1.05, 19.9, 2), self._d(1.05, 99.9, 2)
        a = b * q
        return {"display": f"{fmt(a)} ÷ {fmt(b)}", "expr": f"{fmt(a)}/{fmt(b)}",
                "answer": q,
                "analysis": f"把除数转化为整数后计算：{fmt(a)}÷{fmt(b)}={fmt(q)}。",
                "word": f"{fmt(a)} 千克大米平均装进 {fmt(b)} 个袋子，每个袋子装多少千克？",
                "unit": "千克", "word_answer": f"{fmt(q)}千克"}

    # ----------------------------- 分数 -----------------------------
    def _f_frac_basic(self, lv):
        b = self._i(3, 12)
        a = self._i(1, b - 1)
        if lv == "基础":
            return {"display": f"{a}/{b}", "expr": "", "answer": Fraction(1, b),
                    "analysis": f"{a}/{b} 的分数单位是 1/{b}。",
                    "fill_stem": f"{a}/{b} 的分数单位是（　），它有（　）个这样的分数单位。",
                    "answer_text": f"1/{b}；{a}"}
        if lv == "中等":
            return {"display": f"{a}÷{b}", "expr": f"{a}/{b}", "answer": Fraction(a, b),
                    "analysis": f"{a}÷{b}={a}/{b}。",
                    "fill_stem": f"{a} ÷ {b} 用分数表示是（　）。",
                    "word": f"把 {a} 米长的丝带平均分成 {b} 段，每段长多少米？",
                    "unit": "米", "word_answer": f"{a}/{b}米"}
        m = self._i(2, 6)
        return {"display": f"{m}×{a}/{b}", "expr": f"{m}*{a}/{b}", "answer": Fraction(m * a, b),
                "analysis": f"{m}×{a}/{b}=({m}×{a})/{b}={fmt(Fraction(m * a, b))}。",
                "fill_stem": f"{m} 个 {a}/{b} 是（　）。",
                "word": f"每袋糖重 {a}/{b} 千克，{m} 袋共重多少千克？",
                "unit": "千克", "word_answer": f"{fmt(Fraction(m * a, b))}千克"}

    def _f_frac_cmp(self, lv):
        b = self._i(5, 12)
        a1 = self._i(1, b - 2)
        a2 = self._i(a1 + 1, b - 1)
        big, small = f"{a2}/{b}", f"{a1}/{b}"
        return {"display": f"{a1}/{b} 与 {a2}/{b}", "expr": "", "answer": Fraction(a2, b),
                "answer_text": big,
                "analysis": f"同分母分数比较分子，{a2}>{a1}，所以 {big} 更大。",
                "fill_stem": f"在 {a1}/{b} 和 {a2}/{b} 中，较大的分数是（　）。",
                "choices": [big, small, f"{a1}/{a2}", f"{b}/{a2}"],
                "judge_true": f"同分母分数比较大小，分子大的分数就大",
                "judge_false": f"同分母分数比较大小，分子小的分数反而大"}

    def _f_frac_add(self, lv):
        b = self._i(4, 12) if lv != "提升" else self._i(6, 15)
        a1 = self._i(1, b - 2)
        a2 = self._i(1, b - a1)
        if lv == "基础":
            ans = Fraction(a1 + a2, b)
            return {"display": f"{a1}/{b} + {a2}/{b}", "expr": f"{a1}/{b}+{a2}/{b}",
                    "answer": ans,
                    "analysis": f"同分母分数相加，分母不变，分子相加：({a1}+{a2})/{b}={fmt(ans)}。",
                    "word": f"一根绳子第一次用去全长的 {a1}/{b}，第二次用去全长的 {a2}/{b}，两次共用去全长的几分之几？",
                    "unit": "", "word_answer": fmt(ans)}
        if lv == "中等":
            d = b * 2
            ans = Fraction(a1, b) + Fraction(a2, d)
            return {"display": f"{a1}/{b} + {a2}/{d}", "expr": f"{a1}/{b}+{a2}/{d}",
                    "answer": ans,
                    "analysis": f"先通分，公分母为 {d}，{a1}/{b}={a1 * 2}/{d}，"
                                f"{a1 * 2}/{d}+{a2}/{d}={fmt(ans)}。",
                    "word": f"修路队第一天修了全长的 {a1}/{b}，第二天修了全长的 {a2}/{d}，两天共修全长的几分之几？",
                    "unit": "", "word_answer": fmt(ans)}
        d = b * 3
        ans = Fraction(a1, b) + Fraction(a2, d) + Fraction(1, b)
        return {"display": f"{a1}/{b} + {a2}/{d} + 1/{b}", "expr": f"{a1}/{b}+{a2}/{d}+1/{b}",
                "answer": ans,
                "analysis": f"通分后相加，结果为 {fmt(ans)}。",
                "word": f"果园里苹果占 {a1}/{b}，梨占 {a2}/{d}，桃占 1/{b}，三种水果共占果园的几分之几？",
                "unit": "", "word_answer": fmt(ans)}

    def _f_frac_sub(self, lv):
        b = self._i(5, 12)
        a2 = self._i(1, b - 2)
        a1 = self._i(a2 + 1, b - 1)
        ans = Fraction(a1 - a2, b)
        return {"display": f"{a1}/{b} - {a2}/{b}", "expr": f"{a1}/{b}-{a2}/{b}",
                "answer": ans,
                "analysis": f"同分母分数相减，分母不变，分子相减：({a1}-{a2})/{b}={fmt(ans)}。",
                "word": f"一块地 {a1}/{b} 种白菜，{a2}/{b} 种萝卜，种白菜的面积比种萝卜的多占这块地的几分之几？",
                "unit": "", "word_answer": fmt(ans)}

    def _f_frac_mul(self, lv):
        b = self._i(5, 12)
        a = self._i(1, b - 1)
        if lv == "基础":
            m = self._i(2, 6)
            ans = Fraction(a * m, b)
            return {"display": f"{a}/{b} × {m}", "expr": f"{a}/{b}*{m}", "answer": ans,
                    "analysis": f"分数乘整数，分子与整数相乘：({a}×{m})/{b}={fmt(ans)}。",
                    "word": f"每瓶饮料有 {a}/{b} 升，{m} 瓶共有多少升？",
                    "unit": "升", "word_answer": f"{fmt(ans)}升"}
        d = self._i(3, 9)
        c = self._i(1, d - 1)
        ans = Fraction(a, b) * Fraction(c, d)
        return {"display": f"{a}/{b} × {c}/{d}", "expr": f"{a}/{b}*{c}/{d}", "answer": ans,
                "analysis": f"分子相乘作分子，分母相乘作分母：({a}×{c})/({b}×{d})={fmt(ans)}。",
                "word": f"一块地有 {a}/{b} 公顷，其中 {c}/{d} 种玉米，种玉米的面积是多少公顷？",
                "unit": "公顷", "word_answer": f"{fmt(ans)}公顷"}

    def _f_frac_div(self, lv):
        b = self._i(5, 11)
        a = self._i(1, b - 1)
        if lv == "基础":
            m = self._i(2, 6)
            ans = Fraction(a, b * m)
            return {"display": f"{a}/{b} ÷ {m}", "expr": f"{a}/{b}/{m}", "answer": ans,
                    "analysis": f"分数除以整数等于乘这个整数的倒数：{a}/{b}×1/{m}={fmt(ans)}。",
                    "word": f"把 {a}/{b} 升果汁平均倒进 {m} 个杯子，每杯有多少升？",
                    "unit": "升", "word_answer": f"{fmt(ans)}升"}
        d = self._i(3, 9)
        c = self._i(1, d - 1)
        ans = Fraction(a, b) / Fraction(c, d)
        return {"display": f"{a}/{b} ÷ {c}/{d}", "expr": f"({a}/{b})/({c}/{d})",
                "answer": ans,
                "analysis": f"除以一个分数等于乘它的倒数：{a}/{b}×{d}/{c}={fmt(ans)}。",
                "word": f"每公顷收 {c}/{d} 吨玉米，{a}/{b} 公顷的地一共收多少吨？",
                "unit": "吨", "word_answer": f"{fmt(ans)}吨"}

    def _f_frac_gcd(self, lv):
        if lv == "基础":
            a, b = self._i(5, 12), self._i(5, 12)
            g = math.gcd(a, b)
            return {"display": "", "expr": "", "answer": Fraction(g),
                    "analysis": f"{a} 和 {b} 的最大公因数是 {g}。",
                    "fill_stem": f"{a} 和 {b} 的最大公因数是（　）。",
                    "choices": [str(g), str(g + 1), str(a * b), str(max(a, b))]}
        if lv == "中等":
            a, b = self._i(5, 12), self._i(5, 12)
            l = a * b // math.gcd(a, b)
            return {"display": "", "expr": "", "answer": Fraction(l),
                    "analysis": f"{a} 和 {b} 的最小公倍数是 {l}。",
                    "fill_stem": f"{a} 和 {b} 的最小公倍数是（　）。",
                    "choices": [str(l), str(a * b), str(max(a, b)), str(l + a)]}
        g = self._i(2, 9)
        a, b = g * self._i(2, 9), g * self._i(3, 11)
        if a >= b:
            a, b = b, a + g
        ans = Fraction(a // math.gcd(a, b), b // math.gcd(a, b))
        return {"display": f"{a}/{b}", "expr": f"{a}/{b}", "answer": ans,
                "analysis": f"分子分母同时除以最大公因数 {math.gcd(a, b)}，得 {fmt(ans)}。",
                "fill_stem": f"把 {a}/{b} 化成最简分数是（　）。",
                "word": f"一根彩带长 {a}/{b} 米，化成最简分数是多少米？",
                "unit": "米", "word_answer": f"{fmt(ans)}米"}

    # ----------------------------- 数的认识 -----------------------------
    def _f_num_place(self, lv):
        n = self._i(1000, 9999) if lv == "基础" else self._i(10000, 999999)
        digits = str(n)
        pos = self._i(1, len(digits) - 1)
        d = int(digits[len(digits) - 1 - pos])
        names = ["个", "十", "百", "千", "万", "十万", "百万"]
        return {"display": "", "expr": "", "answer": Fraction(d),
                "analysis": f"{n} 中，从右往左第 {pos + 1} 位是{d}，在{names[pos]}位上，表示 {d} 个{names[pos]}。",
                "fill_stem": f"{n} 中，数字 {d} 在（　）位上。",
                "answer_text": f"{names[pos]}",
                "judge_true": f"{n} 是一个{'五' if len(digits) == 5 else '四'}位数",
                "judge_false": f"{n} 是一个{'六' if len(digits) == 5 else '五'}位数"}

    def _f_num_read(self, lv):
        if lv == "基础":
            n = self._i(10000, 99999)
            return {"display": "", "expr": "", "answer": Fraction(n),
                    "analysis": f"{n} 读作：{self._read_cn(n)}。",
                    "fill_stem": f"{n} 读作（　）。",
                    "answer_text": self._read_cn(n),
                    "choices": [self._read_cn(n), self._read_cn(n)[:-1], f"{n}万", f"{n}千"]}
        n = self._i(100000, 9999999)
        w = round(n / 10000)
        return {"display": "", "expr": "", "answer": Fraction(w),
                "analysis": f"{n} 省略万位后面的尾数约是 {w} 万。",
                "fill_stem": f"{n} 省略万位后面的尾数约是（　）万。",
                "answer_text": str(w),
                "unit": "万",
                "choices": [str(w), str(w + 1), str(w - 1), str(w * 10)]}

    @staticmethod
    def _read_cn(n: int) -> str:
        d = "零一二三四五六七八九"
        units = ["", "十", "百", "千", "万", "十万", "百万", "千万"]
        s = str(n)
        out = []
        zero = False
        length = len(s)
        for i, ch in enumerate(s):
            v = int(ch)
            pos = length - 1 - i
            if v == 0:
                zero = True
                if pos == 4:
                    out.append("万")
                continue
            if zero and out:
                out.append("零")
            zero = False
            out.append(d[v] + units[pos] if pos < len(units) else d[v])
        txt = "".join(out)
        return txt.replace("一十", "十") if txt.startswith("一十") else txt

    def _f_num_factor(self, lv):
        if lv == "基础":
            n = self._i(12, 60)
            fs = [i for i in range(1, n + 1) if n % i == 0]
            return {"display": "", "expr": "", "answer": Fraction(len(fs)),
                    "analysis": f"{n} 的因数有 {', '.join(map(str, fs))}，共 {len(fs)} 个。",
                    "fill_stem": f"{n} 一共有（　）个因数。",
                    "choices": [str(len(fs)), str(len(fs) + 1), str(len(fs) - 1), str(len(fs) + 2)],
                    "judge_true": f"{n} 是偶数", "judge_false": f"{n} 是奇数"}
        if lv == "中等":
            n = self._i(20, 120)
            return {"display": "", "expr": "", "answer": Fraction(n),
                    "analysis": f"{n} 是{'质数' if self._is_prime(n) else '合数'}。",
                    "fill_stem": f"在 20 到 30 之间，既是 2 的倍数又是 3 的倍数的数是（　）。",
                    "answer_text": "24",
                    "choices": ["24", "26", "27", "28"]}
        n = self._i(10, 99)
        s = sum(int(c) for c in str(n))
        return {"display": "", "expr": "", "answer": Fraction(s),
                "analysis": f"{n} 各位数字之和是 {s}，{'是' if s % 3 == 0 else '不是'} 3 的倍数。",
                "fill_stem": f"{n} 的各位数字之和是（　）。",
                "choices": [str(s), str(s + 1), str(s - 1), str(s + 2)]}

    @staticmethod
    def _is_prime(n: int) -> bool:
        if n < 2:
            return False
        for i in range(2, int(n ** 0.5) + 1):
            if n % i == 0:
                return False
        return True

    # ----------------------------- 单位换算 -----------------------------
    def _f_unit_len(self, lv):
        if lv == "基础":
            pairs = [("米", "厘米", 100), ("厘米", "毫米", 10), ("千米", "米", 1000)]
        else:
            pairs = [("分米", "厘米", 10), ("千米", "米", 1000), ("米", "毫米", 1000)]
        big, small, rate = self.rng.choice(pairs)
        v = self._i(2, 9) if lv != "提升" else self._i(12, 48)
        if lv == "提升":
            v2 = self._i(1, rate - 1) if rate >= 10 else 0
            ans = Fraction(v * rate + v2)
            return {"display": f"{v} {big} {v2} {small}", "expr": f"{v}*{rate}+{v2}",
                    "answer": ans,
                    "analysis": f"1 {big}={rate} {small}，{v} {big}={v * rate} {small}，"
                                f"再加 {v2} {small}，共 {v * rate + v2} {small}。",
                    "fill_stem": f"{v} {big} {v2} {small}=（　）{small}。",
                    "unit": small,
                    "word": f"一条绳子长 {v} {big} {v2} {small}，合多少{small}？",
                    "word_answer": f"{v * rate + v2}{small}"}
        ans = Fraction(v * rate)
        return {"display": f"{v} {big}", "expr": f"{v}*{rate}", "answer": ans,
                "analysis": f"1 {big}={rate} {small}，所以 {v} {big}={v * rate} {small}。",
                "fill_stem": f"{v} {big}=（　）{small}。",
                "unit": small,
                "word": f"一根木棒长 {v} {big}，合多少{small}？",
                "word_answer": f"{v * rate}{small}"}

    def _f_unit_mass(self, lv):
        pairs = [("吨", "千克", 1000), ("千克", "克", 1000)]
        big, small, rate = self.rng.choice(pairs)
        v = self._i(2, 9)
        ans = Fraction(v * rate)
        return {"display": f"{v} {big}", "expr": f"{v}*{rate}", "answer": ans,
                "analysis": f"1 {big}={rate} {small}，{v} {big}={v * rate} {small}。",
                "fill_stem": f"{v} {big}=（　）{small}。",
                "unit": small,
                "word": f"一辆货车载重 {v} {big}，合多少{small}？",
                "word_answer": f"{v * rate}{small}"}

    def _f_unit_area(self, lv):
        pairs = [("平方米", "平方分米", 100), ("平方分米", "平方厘米", 100),
                 ("公顷", "平方米", 10000), ("平方千米", "公顷", 100)]
        big, small, rate = self.rng.choice(pairs)
        v = self._i(2, 9) if lv != "提升" else self._i(3, 15)
        ans = Fraction(v * rate)
        return {"display": f"{v} {big}", "expr": f"{v}*{rate}", "answer": ans,
                "analysis": f"1 {big}={rate} {small}，{v} {big}={v * rate} {small}。",
                "fill_stem": f"{v} {big}=（　）{small}。",
                "unit": small,
                "word": f"一块菜地面积是 {v} {big}，合多少{small}？",
                "word_answer": f"{v * rate}{small}"}

    def _f_unit_volume(self, lv):
        pairs = [("立方分米", "立方厘米", 1000), ("升", "毫升", 1000)]
        big, small, rate = self.rng.choice(pairs)
        v = self._i(2, 9)
        ans = Fraction(v * rate)
        return {"display": f"{v} {big}", "expr": f"{v}*{rate}", "answer": ans,
                "analysis": f"1 {big}={rate} {small}，{v} {big}={v * rate} {small}。",
                "fill_stem": f"{v} {big}=（　）{small}。",
                "unit": small,
                "word": f"一个容器能装 {v} {big} 的水，合多少{small}？",
                "word_answer": f"{v * rate}{small}"}

    def _f_unit_time(self, lv):
        if lv == "基础":
            h = self._i(1, 5)
            return {"display": f"{h} 时", "expr": f"{h}*60", "answer": Fraction(h * 60),
                    "analysis": f"1 时=60 分，{h} 时={h * 60} 分。",
                    "fill_stem": f"{h} 时=（　）分。", "unit": "分",
                    "word": f"小明每天读书 {h} 时，合多少分？",
                    "word_answer": f"{h * 60}分"}
        if lv == "中等":
            m = self._i(2, 9)
            return {"display": f"{m} 分", "expr": f"{m}*60", "answer": Fraction(m * 60),
                    "analysis": f"1 分=60 秒，{m} 分={m * 60} 秒。",
                    "fill_stem": f"{m} 分=（　）秒。", "unit": "秒",
                    "word": f"一节课的练习时间是 {m} 分，合多少秒？",
                    "word_answer": f"{m * 60}秒"}
        h, m = self._i(2, 6), self._i(1, 3)
        start = self._i(8, 11)
        ans = h * 60 + m
        return {"display": f"{h} 时 {m} 分", "expr": f"{h}*60+{m}", "answer": Fraction(ans),
                "analysis": f"{h} 时={h * 60} 分，再加 {m} 分，共 {ans} 分。",
                "fill_stem": f"从 {start}:00 到 {start + h}:{m:02d}，经过了（　）分。",
                "unit": "分",
                "word": f"小明 {start}:00 开始写作业，{start + h}:{m:02d} 写完，一共用了多少分？",
                "word_answer": f"{ans}分"}

    # ----------------------------- 图形与几何 -----------------------------
    def _f_geo_rect(self, lv):
        if lv == "基础":
            a, b = self._i(3, 12), self._i(2, 9)
        elif lv == "中等":
            a, b = self._i(12, 45), self._i(6, 30)
        else:
            a, b = self._i(15, 60), self._i(8, 40)
        kind = self.rng.choice(["area", "perimeter"]) if lv != "基础" else "area"
        if kind == "area":
            ans = a * b
            return {"display": f"{a} × {b}", "expr": f"{a}*{b}", "answer": Fraction(ans),
                    "analysis": f"长方形面积=长×宽，{a}×{b}={ans}（平方米）。",
                    "unit": "平方米",
                    "fill_stem": f"一个长方形长 {a} 米、宽 {b} 米，面积是（　）平方米。",
                    "word": f"一个长方形花坛长 {a} 米、宽 {b} 米，它的面积是多少平方米？",
                    "word_answer": f"{ans}平方米"}
        ans = (a + b) * 2
        return {"display": f"({a} + {b}) × 2", "expr": f"({a}+{b})*2",
                "answer": Fraction(ans),
                "analysis": f"长方形周长=(长+宽)×2=({a}+{b})×2={ans}（米）。",
                "unit": "米",
                "fill_stem": f"一个长方形长 {a} 米、宽 {b} 米，周长是（　）米。",
                "word": f"一块长方形草地长 {a} 米、宽 {b} 米，绕它走一圈是多少米？",
                "word_answer": f"{ans}米"}

    def _f_geo_poly(self, lv):
        kind = self.rng.choice(["平行四边形", "三角形", "梯形"]) if lv != "基础" else "平行四边形"
        if kind == "平行四边形":
            b, h = self._i(4, 12) * 2, self._i(3, 9)
            ans = b * h
            return {"display": f"{b} × {h}", "expr": f"{b}*{h}", "answer": Fraction(ans),
                    "analysis": f"平行四边形面积=底×高={b}×{h}={ans}（平方厘米）。",
                    "unit": "平方厘米",
                    "fill_stem": f"一个平行四边形的底是 {b} 厘米，高是 {h} 厘米，面积是（　）平方厘米。",
                    "word": f"一块平行四边形菜地的底是 {b} 米，高是 {h} 米，面积是多少平方米？",
                    "word_answer": f"{ans}平方米"}
        if kind == "三角形":
            b, h = self._i(3, 12) * 2, self._i(2, 9)
            ans = b * h // 2
            return {"display": f"{b} × {h} ÷ 2", "expr": f"{b}*{h}/2", "answer": Fraction(ans),
                    "analysis": f"三角形面积=底×高÷2={b}×{h}÷2={ans}（平方厘米）。",
                    "unit": "平方厘米",
                    "fill_stem": f"一个三角形的底是 {b} 厘米，高是 {h} 厘米，面积是（　）平方厘米。",
                    "word": f"一块三角形红领巾的底是 {b} 厘米，高是 {h} 厘米，面积是多少平方厘米？",
                    "word_answer": f"{ans}平方厘米"}
        a1, a2, h = self._i(2, 8), self._i(4, 12), self._i(2, 8)
        ans = Fraction((a1 + a2) * h, 2)
        return {"display": f"({a1} + {a2}) × {h} ÷ 2", "expr": f"({a1}+{a2})*{h}/2",
                "answer": ans,
                "analysis": f"梯形面积=(上底+下底)×高÷2=({a1}+{a2})×{h}÷2={fmt(ans)}（平方厘米）。",
                "unit": "平方厘米",
                "fill_stem": f"一个梯形上底 {a1} 米、下底 {a2} 米、高 {h} 米，面积是（　）平方米。",
                "word": f"一块梯形菜地上底 {a1} 米、下底 {a2} 米、高 {h} 米，面积是多少平方米？",
                "word_answer": f"{fmt(ans)}平方米"}

    def _f_geo_vol(self, lv):
        if lv == "基础":
            a, b, c = self._i(2, 8), self._i(2, 8), self._i(2, 8)
        else:
            a, b, c = self._i(3, 15), self._i(2, 12), self._i(2, 10)
        kind = self.rng.choice(["体积", "表面积"])
        if kind == "体积":
            ans = a * b * c
            return {"display": f"{a} × {b} × {c}", "expr": f"{a}*{b}*{c}",
                    "answer": Fraction(ans),
                    "analysis": f"长方体体积=长×宽×高={a}×{b}×{c}={ans}（立方分米）。",
                    "unit": "立方分米",
                    "fill_stem": f"一个长方体长 {a} 分米、宽 {b} 分米、高 {c} 分米，体积是（　）立方分米。",
                    "word": f"一个长方体水箱长 {a} 分米、宽 {b} 分米、高 {c} 分米，它的体积是多少立方分米？",
                    "word_answer": f"{ans}立方分米"}
        ans = 2 * (a * b + a * c + b * c)
        return {"display": f"({a} × {b} + {a} × {c} + {b} × {c}) × 2",
                "expr": f"({a}*{b}+{a}*{c}+{b}*{c})*2", "answer": Fraction(ans),
                "analysis": f"长方体表面积=(长×宽+长×高+宽×高)×2={ans}（平方分米）。",
                "unit": "平方分米",
                "fill_stem": f"一个长方体长 {a} 分米、宽 {b} 分米、高 {c} 分米，表面积是（　）平方分米。",
                "word": f"做一个长 {a} 分米、宽 {b} 分米、高 {c} 分米的长方体纸盒，至少需要多少平方分米纸板？",
                "word_answer": f"{ans}平方分米"}

    def _f_geo_circle(self, lv):
        r = self._i(2, 9) if lv != "提升" else self._i(3, 15)
        if lv == "基础":
            ans = Fraction(str(round(3.14 * 2 * r, 2)))
            return {"display": f"2 × 3.14 × {r}", "expr": f"2*3.14*{r}", "answer": ans,
                    "analysis": f"圆的周长 C=2πr=2×3.14×{r}={fmt(ans)}（厘米）。",
                    "unit": "厘米",
                    "fill_stem": f"一个圆的半径是 {r} 厘米，周长是（　）厘米。（π 取 3.14）",
                    "word": f"一个圆形花坛的半径是 {r} 米，绕它走一圈是多少米？（π 取 3.14）",
                    "word_answer": f"{fmt(ans)}米"}
        ans = Fraction(str(round(3.14 * r * r, 2)))
        return {"display": f"3.14 × {r} × {r}", "expr": f"3.14*{r}*{r}", "answer": ans,
                "analysis": f"圆的面积 S=πr²=3.14×{r}×{r}={fmt(ans)}（平方厘米）。",
                "unit": "平方厘米",
                "fill_stem": f"一个圆的半径是 {r} 厘米，面积是（　）平方厘米。（π 取 3.14）",
                "word": f"一个圆形水池的半径是 {r} 米，它的面积是多少平方米？（π 取 3.14）",
                "word_answer": f"{fmt(ans)}平方米"}

    def _f_geo_cyl(self, lv):
        r, h = self._i(2, 6), self._i(3, 12)
        kind = self.rng.choice(["体积", "侧面积", "圆锥"])
        if kind == "圆锥":
            ans = Fraction(str(round(3.14 * r * r * h / 3, 2)))
            return {"display": f"3.14 × {r} × {r} × {h} ÷ 3",
                    "expr": f"3.14*{r}*{r}*{h}/3", "answer": ans,
                    "analysis": f"圆锥体积 V=1/3πr²h=3.14×{r}²×{h}÷3={fmt(ans)}（立方厘米）。",
                    "unit": "立方厘米",
                    "fill_stem": f"一个圆锥的底面半径是 {r} 厘米，高是 {h} 厘米，体积是（　）立方厘米。（π 取 3.14，得数保留两位小数）",
                    "calc_stem": f"计算：3.14 × {r} × {r} × {h} ÷ 3（得数保留两位小数）",
                    "word": f"一个圆锥形沙堆底面半径 {r} 米、高 {h} 米，体积是多少立方米？（π 取 3.14，得数保留两位小数）",
                    "word_answer": f"{fmt(ans)}立方米"}
        if kind == "侧面积":
            ans = Fraction(str(round(2 * 3.14 * r * h, 2)))
            return {"display": f"2 × 3.14 × {r} × {h}", "expr": f"2*3.14*{r}*{h}",
                    "answer": ans,
                    "analysis": f"圆柱侧面积=底面周长×高=2×3.14×{r}×{h}={fmt(ans)}（平方厘米）。",
                    "unit": "平方厘米",
                    "fill_stem": f"一个圆柱的底面半径是 {r} 厘米，高是 {h} 厘米，侧面积是（　）平方厘米。（π 取 3.14）",
                    "word": f"一个圆柱形茶叶罐底面半径 {r} 厘米、高 {h} 厘米，它的侧面积是多少平方厘米？（π 取 3.14）",
                    "word_answer": f"{fmt(ans)}平方厘米"}
        ans = Fraction(str(round(3.14 * r * r * h, 2)))
        return {"display": f"3.14 × {r} × {r} × {h}", "expr": f"3.14*{r}*{r}*{h}",
                "answer": ans,
                "analysis": f"圆柱体积=底面积×高=3.14×{r}×{r}×{h}={fmt(ans)}（立方厘米）。",
                "unit": "立方厘米",
                "fill_stem": f"一个圆柱的底面半径是 {r} 厘米，高是 {h} 厘米，体积是（　）立方厘米。（π 取 3.14）",
                "word": f"一个圆柱形水桶底面半径 {r} 分米、高 {h} 分米，容积是多少立方分米？（π 取 3.14）",
                "word_answer": f"{fmt(ans)}立方分米"}

    def _f_geo_angle(self, lv):
        if lv == "基础":
            a = self._i(25, 85)
            b = 90 - a
            return {"display": f"90 - {a}", "expr": f"90-{a}", "answer": Fraction(b),
                    "analysis": f"直角三角形两个锐角的和是 90°，另一个锐角是 90°-{a}°={b}°。",
                    "unit": "度",
                    "fill_stem": f"直角三角形中一个锐角是 {a}°，另一个锐角是（　）°。",
                    "word": f"一块直角三角形木板的一个锐角是 {a}°，另一个锐角是多少度？",
                    "word_answer": f"{b}度"}
        a, b = self._i(20, 80), self._i(20, 80)
        ans = 180 - a - b
        if ans <= 0:
            a, b = 40, 60
            ans = 80
        return {"display": f"180 - {a} - {b}", "expr": f"180-{a}-{b}", "answer": Fraction(ans),
                "analysis": f"三角形内角和是 180°，第三个角是 180°-{a}°-{b}°={ans}°。",
                "unit": "度",
                "fill_stem": f"一个三角形中两个角分别是 {a}° 和 {b}°，第三个角是（　）°。",
                "word": f"一个三角形两个内角分别是 {a}° 和 {b}°，第三个内角是多少度？",
                "word_answer": f"{ans}度"}

    def _f_geo_shape(self, lv):
        options = [
            ("长方形的对边（　），四个角都是（　）角。", "相等；直", ["相等；直", "不相等；锐", "相等；锐", "不相等；直"]),
            ("正方形有（　）条边，它们都（　）。", "4；相等", ["4；相等", "3；相等", "4；不相等", "2；相等"]),
            ("三角形有（　）条边，（　）个角。", "3；3", ["3；3", "4；4", "3；4", "4；3"]),
            ("平行四边形容易变形，具有（　）性。", "不稳定", ["不稳定", "稳定", "对称", "旋转"]),
            ("一个三角形至少有（　）个锐角。", "2", ["2", "1", "3", "0"]),
        ]
        stem, ans, choices = self.rng.choice(options)
        return {"display": "", "expr": "", "answer": Fraction(0), "analysis": f"正确答案：{ans}。",
                "fill_stem": stem, "answer_text": ans, "choices": choices,
                "judge_true": "平行四边形的两组对边分别平行且相等",
                "judge_false": "平行四边形只有一组对边平行"}

    def _f_geo_dir(self, lv):
        return {"display": "", "expr": "", "answer": Fraction(0),
                "analysis": "地图上通常按“上北下南、左西右东”确定方向。",
                "fill_stem": "地图上通常按上北下南、左（　）右（　）确定方向。",
                "answer_text": "西；东", "choices": ["西；东", "东；西", "南；北", "北；南"],
                "judge_true": "地图上通常用上北下南、左西右东表示方向",
                "judge_false": "地图上通常用上南下北、左东右西表示方向"}

    def _f_geo_coord(self, lv):
        x, y = self._i(1, 8), self._i(1, 8)
        return {"display": "", "expr": "", "answer": Fraction(y),
                "analysis": f"数对 ({x}, {y}) 表示第 {x} 列第 {y} 行。",
                "fill_stem": f"数对 ({x}, {y}) 表示第 {x} 列第（　）行。",
                "word": f"小明坐在第 {x} 列第 {y} 行，用数对怎样表示？",
                "unit": "", "word_answer": f"({x}, {y})",
                "choices": [f"{y}", f"{x}", f"{x + 1}", f"{y + 1}"]}

    # ----------------------------- 统计 -----------------------------
    def _f_stat_avg(self, lv):
        n = self._i(3, 5)
        base = self._i(80, 95) if lv != "基础" else self._i(20, 40)
        nums = [base + self._i(-4, 4) for _ in range(n - 1)]
        s = sum(nums)
        last = base * n - s
        nums.append(last)
        total = sum(nums)
        ans = Fraction(total, n)
        joined = "、".join(str(x) for x in nums)
        return {"display": f"({'+'.join(map(str, nums))}) ÷ {n}",
                "expr": f"({'+'.join(map(str, nums))})/{n}", "answer": ans,
                "analysis": f"平均数=总数÷个数={total}÷{n}={fmt(ans)}。",
                "unit": "",
                "fill_stem": f"四名同学的成绩分别是 {joined} 分，平均分是（　）分。",
                "word": f"{n} 名同学一分钟跳绳分别是 {joined} 下，平均每人跳多少下？",
                "word_answer": f"{fmt(ans)}下"}

    def _f_stat_chart(self, lv):
        n = self._i(3, 5)
        nums = [self._i(6, 20) for _ in range(n)]
        total = sum(nums)
        ans = Fraction(total, n)
        return {"display": f"({' + '.join(map(str, nums))}) ÷ {n}",
                "expr": f"({'+'.join(map(str, nums))})/{n}", "answer": ans,
                "analysis": f"总数为 {total}，平均数为 {total}÷{n}={fmt(ans)}。",
                "fill_stem": f"某班 {n} 个小组的人数分别是 {'、'.join(map(str, nums))} 人，平均每组（　）人。",
                "answer_text": fmt(ans),
                "word": f"统计图中 {n} 个小组的人数分别是 {'、'.join(map(str, nums))} 人，平均每组多少人？",
                "word_answer": f"{fmt(ans)}人"}

    # ----------------------------- 百分数 / 比 -----------------------------
    def _f_pct_basic(self, lv):
        if lv == "基础":
            a = self._d(0.05, 0.95, 2)
            ans = Fraction(a * 100)
            return {"display": f"{fmt(a)} × 100", "expr": f"{fmt(a)}*100", "answer": ans,
                    "analysis": f"把小数化成百分数，小数点向右移动两位并添上%：{fmt(a)}={fmt(ans)}%。",
                    "fill_stem": f"把 {fmt(a)} 化成百分数是（　）%。", "unit": "%",
                    "word": f"一件商品降价后价格是原价的 {fmt(a)}，这个数化成百分数是多少？",
                    "word_answer": f"{fmt(ans)}%"}
        b = self._i(4, 20)
        a = self._i(1, b - 1) * 5
        ans = Fraction(a * 100, b)
        return {"display": f"{a}/{b} × 100", "expr": f"{a}/{b}*100", "answer": ans,
                "analysis": f"{a}/{b}={fmt(Fraction(a, b))}，化成百分数是 {fmt(ans)}%。",
                "fill_stem": f"把 {a}/{b} 化成百分数是（　）%。", "unit": "%",
                "word": f"六（1）班女生占全班的 {a}/{b}，这个分数化成百分数是多少？",
                "word_answer": f"{fmt(ans)}%"}

    def _f_pct_rate(self, lv):
        total = self.rng.choice([40, 50, 60, 80, 100])
        part = self._i(int(total * 0.7), total)
        ans = Fraction(part * 100, total)
        return {"display": f"{part} ÷ {total} × 100", "expr": f"{part}/{total}*100",
                "answer": ans,
                "analysis": f"百分率=部分÷总数×100%={part}÷{total}×100%={fmt(ans)}%。",
                "fill_stem": f"六年级共有 {total} 人，今天到校 {part} 人，出勤率是（　）%。",
                "unit": "%",
                "word": f"六年级共有 {total} 人，今天到校 {part} 人，求出勤率。",
                "word_answer": f"{fmt(ans)}%"}

    def _f_pct_apply(self, lv):
        base = self.rng.choice([80, 120, 150, 200, 240, 300])
        zhe = self.rng.choice([7, 8, 9])
        ans = Fraction(base * zhe, 10)
        return {"display": f"{base} × {zhe}/10", "expr": f"{base}*{zhe}/10", "answer": ans,
                "analysis": f"打{zhe}折就是按原价的 {zhe}/10 出售，{base}×{zhe}/10={fmt(ans)}（元）。",
                "fill_stem": f"一件商品原价 {base} 元，打{zhe}折后的价格是（　）元。",
                "unit": "元",
                "word": f"一件上衣原价 {base} 元，商场打{zhe}折出售，现价多少元？",
                "word_answer": f"{fmt(ans)}元"}

    def _f_ratio(self, lv):
        if lv == "基础":
            a, b = self._i(2, 9), self._i(2, 9)
            g = math.gcd(a, b)
            return {"display": "", "expr": "", "answer": Fraction(a, b),
                    "analysis": f"{a}:{b} 化成最简整数比是 {a // g}:{b // g}。",
                    "fill_stem": f"把 {a}:{b} 化成最简整数比是（　）。",
                    "answer_text": f"{a // g}:{b // g}",
                    "choices": [f"{a // g}:{b // g}", f"{b // g}:{a // g}", f"{a}:{b * 2}", f"{a * 2}:{b}"]}
        total = self.rng.choice([120, 180, 240, 360])
        a, b = self.rng.choice([(2, 3), (3, 5), (1, 3), (5, 7)])
        ans = Fraction(total * a, a + b)
        return {"display": f"{total} × {a}/{a + b}", "expr": f"{total}*{a}/{a + b}",
                "answer": ans,
                "analysis": f"总份数是 {a + b} 份，每份 {total}÷{a + b}={fmt(Fraction(total, a + b))}，"
                            f"取 {a} 份得 {fmt(ans)}。",
                "fill_stem": f"把 {total} 本图书按 {a}:{b} 分给甲、乙两班，甲班分得（　）本。",
                "unit": "本",
                "word": f"学校把 {total} 本图书按 {a}:{b} 分给甲、乙两个班，甲班分得多少本？",
                "word_answer": f"{fmt(ans)}本"}

    # ----------------------------- 方程 / 规律 / 负数 / 可能性 -----------------------------
    def _f_eq_solve(self, lv):
        x = self._i(2, 12)
        a = self._i(2, 9)
        b = self._i(1, 30)
        ans = Fraction(x)
        return {"display": f"{a}x + {b} = {a * x + b}",
                "expr": f"({a * x + b}-{b})/{a}", "answer": ans,
                "analysis": f"{a}x={a * x + b}-{b}={a * x}，x={a * x}÷{a}={x}。",
                "fill_stem": f"方程 {a}x + {b} = {a * x + b} 的解是 x=（　）。",
                "word": f"{a} 个同样的笔记本和一支 {b} 元的笔一共 {a * x + b} 元，每个笔记本多少元？（列方程解答）",
                "word_answer": f"x={x}"}

    def _f_eq_expr(self, lv):
        a = self._i(3, 9)
        m = self._i(2, 6)
        return {"display": "", "expr": "", "answer": Fraction(a * m),
                "analysis": f"买 {m} 支笔，每支 a 元，共需 {m}a 元；当 a={a} 时需要 {a * m} 元。",
                "fill_stem": f"每支笔 a 元，买 {m} 支需要（　）元；当 a={a} 时，需要（　）元。",
                "answer_text": f"{m}a；{a * m}",
                "word": f"每支笔 a 元，买 {m} 支一共需要多少元？当 a={a} 时是多少元？",
                "word_answer": f"{a * m}元"}

    def _f_eq_word(self, lv):
        x = self._i(5, 20)
        a = self._i(2, 6)
        extra = self._i(3, 20)
        total = a * x + extra
        return {"display": "", "expr": f"({total}-{extra})/{a}", "answer": Fraction(x),
                "analysis": f"设每盒 x 支，则 {a}x+{extra}={total}，解得 x={x}。",
                "fill_stem": f"若 {a}x+{extra}={total}，则 x=（　）。",
                "word": f"学校买了 {a} 盒粉笔，又买了 {extra} 盒白粉笔，一共 {total} 盒。每盒装多少盒？（列方程解答）",
                "word_answer": f"x={x}"}

    def _f_pat_count(self, lv):
        kind = self.rng.choice(["植树", "鸡兔同笼", "搭配"])
        if kind == "植树":
            step = self._i(4, 10)
            n = self._i(6, 15)
            ans = n + 1
            return {"display": f"{n * step} ÷ {step} + 1", "expr": f"{n * step}/{step}+1",
                    "answer": Fraction(ans),
                    "analysis": f"两端都栽：棵数=间隔数+1={n}+1={ans}（棵）。",
                    "unit": "棵",
                    "fill_stem": f"一条 {n * step} 米长的小路，每隔 {step} 米栽一棵树（两端都栽），一共要栽（　）棵。",
                    "word": f"在一条 {n * step} 米长的小路一旁栽树，每隔 {step} 米栽一棵，两端都栽，一共要栽多少棵？",
                    "word_answer": f"{ans}棵"}
        if kind == "鸡兔同笼":
            rabbits = self._i(2, 8)
            chickens = self._i(3, 10)
            heads = rabbits + chickens
            legs = rabbits * 4 + chickens * 2
            return {"display": f"({legs} - {heads} × 2) ÷ (4 - 2)",
                    "expr": f"({legs}-{heads}*2)/2", "answer": Fraction(rabbits),
                    "analysis": f"假设全是鸡，脚数为 {heads * 2}，比实际少 {legs - heads * 2} 只脚，"
                                f"每只兔多 2 只脚，所以兔有 {rabbits} 只。",
                    "unit": "只",
                    "fill_stem": f"鸡兔同笼，共有 {heads} 个头、{legs} 只脚，兔有（　）只。",
                    "word": f"鸡兔同笼，共有 {heads} 个头、{legs} 只脚，兔有多少只？",
                    "word_answer": f"{rabbits}只"}
        tops, bottoms = self._i(2, 5), self._i(2, 5)
        ans = tops * bottoms
        return {"display": f"{tops} × {bottoms}", "expr": f"{tops}*{bottoms}",
                "answer": Fraction(ans),
                "analysis": f"每件上衣配 {bottoms} 条裤子，{tops} 件上衣共有 {tops}×{bottoms}={ans} 种搭配。",
                "unit": "种",
                "fill_stem": f"有 {tops} 件不同的上衣和 {bottoms} 条不同的裤子，一共有（　）种不同的搭配。",
                "word": f"小丽有 {tops} 件不同的上衣和 {bottoms} 条不同的裤子，一共有多少种不同的穿法？",
                "word_answer": f"{ans}种"}

    def _f_neg(self, lv):
        a = self._i(1, 20)
        return {"display": "", "expr": "", "answer": Fraction(-a),
                "analysis": f"零下 {a}℃ 记作 -{a}℃。",
                "fill_stem": f"如果零上 5℃ 记作 +5℃，那么零下 {a}℃ 记作（　）℃。",
                "answer_text": f"-{a}",
                "word": f"某地某天最低气温是零下 {a}℃，用负数表示是多少℃？",
                "word_answer": f"-{a}℃",
                "choices": [f"-{a}", f"+{a}", f"{a}", f"-{a + 1}"]}

    def _f_poss(self, lv):
        r, w = self._i(2, 6), self._i(1, 5)
        ans = Fraction(r, r + w)
        return {"display": f"{r}/({r}+{w})", "expr": f"{r}/({r}+{w})", "answer": ans,
                "analysis": f"摸到红球的可能性是 {r}÷({r}+{w})={fmt(ans)}。",
                "fill_stem": f"袋子里有 {r} 个红球和 {w} 个白球，任意摸一个，摸到红球的可能性是（　）。",
                "answer_text": fmt(ans),
                "word": f"袋子里有 {r} 个红球和 {w} 个白球，任意摸一个，摸到红球的可能性是多少？",
                "word_answer": fmt(ans)}

    def _f_generic(self, lv):
        a, b = self._i(12, 45), self._i(3, 9)
        ans = a * b
        return {"display": f"{a} × {b}", "expr": f"{a}*{b}", "answer": Fraction(ans),
                "analysis": f"{a}×{b}={ans}。",
                "word": f"每盒有 {a} 个鸡蛋，{b} 盒一共有多少个？",
                "unit": "个", "word_answer": f"{ans}个"}
