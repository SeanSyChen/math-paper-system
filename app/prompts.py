"""五类题型的提示词模板（提示工程模块）。

设计要点：
1. 角色设定 + 任务说明 + 约束条件 + 参考示例 + 输出格式，符合结构化提示设计；
2. 强约束：年级锁定、知识点锁定、难度锁定、防超纲；
3. 要求模型给出 answer_expression，便于生成后自动复算校验；
4. 支持携带校验失败原因进行二次修正生成（迭代优化提示）。
"""

from __future__ import annotations

import json

SYSTEM_PROMPT = (
    "你是一名资深的小学数学教研员和命题专家，熟悉《义务教育数学课程标准（2022 年版）》"
    "与人教版小学数学教材。你的任务是按照给定的年级、知识点、难度和题型命制一道高质量的"
    "小学数学试题，并保证答案绝对正确、解析清晰。你只输出 JSON，不输出任何解释性文字。"
)

DIFFICULTY_SPEC = {
    "基础": "考查概念的直接理解和一步计算，数据简单（两位数以内或简单小数、分数），不设陷阱。",
    "中等": "需要两步计算或一次简单推理，数据适中，可结合生活情境，允许一个易错点。",
    "提升": "需要三步及以上计算、综合运用或逆向思考，数据稍复杂，可含多余条件或需要转化。",
}

TYPE_SPEC = {
    "选择": {
        "desc": "单项选择题，4 个选项，有且只有一个正确。",
        "rule": "- options 必须是 4 个选项，形如 \"A. 12\" \"B. 15\"；answer 填选项字母（A/B/C/D）。\n"
                "- 干扰项要来自学生常见错误（如小数点位置错、单位没换算、进位遗漏），不能随意乱写。",
        "example": {
            "type": "选择", "stem": "计算 1.2×3.5 的结果是（　）。",
            "options": ["A. 4.2", "B. 42", "C. 0.42", "D. 4.02"],
            "answer": "A", "analysis": "1.2×3.5=4.2，两个因数共有两位小数，积也有两位小数。",
            "knowledge_point": "小数乘小数", "difficulty": "基础", "answer_expression": "1.2*3.5",
        },
    },
    "填空": {
        "desc": "填空题，题干中用（　）表示填空位置。",
        "rule": "- stem 中必须含有中文括号（　）作为空位，空位数量不超过 2 个。\n"
                "- answer 只写答案本身，多个空用“；”分隔，带单位的要写单位。",
        "example": {
            "type": "填空", "stem": "3 米 5 厘米=（　）厘米。",
            "options": [], "answer": "305", "analysis": "3 米=300 厘米，300+5=305 厘米。",
            "knowledge_point": "长度单位间的换算", "difficulty": "基础", "answer_expression": "3*100+5",
        },
    },
    "判断": {
        "desc": "判断题，判断给出的说法是否正确。",
        "rule": "- stem 是一句完整的数学陈述句，末尾用“（　）”。\n"
                "- answer 只能是“正确”或“错误”。\n"
                "- 错误命题要错得明确，且解析中要说明错在哪里。",
        "example": {
            "type": "判断", "stem": "两个因数的末尾一共有 2 个 0，积的末尾至少有 2 个 0。（　）",
            "options": [], "answer": "正确",
            "analysis": "末尾的 0 会保留在积中，所以积的末尾至少有 2 个 0。",
            "knowledge_point": "因数末尾有 0 的乘法", "difficulty": "基础", "answer_expression": "",
        },
    },
    "计算": {
        "desc": "计算题，要求写出计算结果。",
        "rule": "- stem 以“计算：”开头，只包含算式，不含情境描述。\n"
                "- answer 只写结果（分数用 a/b 形式，小数保留最简形式）。\n"
                "- answer_expression 必须是可以用 Python 直接求值的算式（乘号用 *，除号用 /）。",
        "example": {
            "type": "计算", "stem": "计算：2.4×1.5",
            "options": [], "answer": "3.6", "analysis": "2.4×1.5=3.6。",
            "knowledge_point": "小数乘小数", "difficulty": "基础", "answer_expression": "2.4*1.5",
        },
    },
    "应用": {
        "desc": "应用题，结合生活情境，需要列式计算。",
        "rule": "- stem 情境贴近小学生生活（购物、行程、测量、分物等），条件充分、问题明确、答案唯一。\n"
                "- 不超过 120 字，不使用该年级未学的概念。\n"
                "- answer 写最终结果并带单位；answer_expression 写最终求值的算式。",
        "example": {
            "type": "应用", "stem": "每千克苹果 6.5 元，妈妈买了 2.4 千克，一共需要多少元？",
            "options": [], "answer": "15.6 元", "analysis": "6.5×2.4=15.6（元）。",
            "knowledge_point": "小数乘小数", "difficulty": "基础", "answer_expression": "6.5*2.4",
        },
    },
}

OUTPUT_SCHEMA = {
    "type": "题型（选择/填空/判断/计算/应用）",
    "stem": "题干文本",
    "options": ["选项列表，非选择题为空数组"],
    "answer": "答案",
    "analysis": "解析",
    "knowledge_point": "知识点名称",
    "difficulty": "难度（基础/中等/提升）",
    "answer_expression": "可求值的算式，无法给出时为空字符串",
}


def build_prompt(kp: dict, qtype: str, difficulty: str, feedback: list[str] | None = None) -> tuple[str, str]:
    """根据知识点、题型、难度构造提示词。"""
    spec = TYPE_SPEC[qtype]
    diff = DIFFICULTY_SPEC[difficulty]
    rules = [
        f"1. 年级锁定：只能使用{kp['grade_text']}及以前学过的数学知识，严禁超纲（如低年级不得使用负数、方程、比例）。",
        f"2. 知识点锁定：本题必须且只能考查「{kp['name']}」，所属单元「{kp['unit']}」，领域「{kp['domain']}」。",
        f"3. 难度锁定：难度为「{difficulty}」——{diff}",
        f"4. 题型要求：{spec['desc']}",
        f"5. 课标要求（命题依据）：{kp['description']}",
        "6. 题干表述清晰、无歧义、无错别字，不得出现“略”“如图”等无法呈现的内容。",
        "7. 必须自检：先在心里列式计算，确认答案唯一且正确，再输出。",
    ]
    feedback_text = ""
    if feedback:
        feedback_text = "\n本次生成必须修正以下问题：\n" + "\n".join(
            f"- {f}" for f in feedback)

    user = f"""请命题一道小学{qtype}题。

【命题约束】
{chr(10).join(rules)}

【{qtype}题专门要求】
{spec['rule']}

【参考示例（仅示范格式与风格，不要照抄数据）】
{json.dumps(spec['example'], ensure_ascii=False, indent=2)}

【输出格式】
严格输出一个 JSON 对象，字段如下（不要加代码块标记、不要加多余文字）：
{json.dumps(OUTPUT_SCHEMA, ensure_ascii=False, indent=2)}
{feedback_text}
"""
    return SYSTEM_PROMPT, user


def build_batch_prompt(kp: dict, qtype: str, difficulty: str, n: int) -> tuple[str, str]:
    """一次生成多题（用于批量出题，降低调用次数）。"""
    system, user = build_prompt(kp, qtype, difficulty)
    user = user.replace(
        f"请命题一道小学{qtype}题。",
        f"请命题 {n} 道不同的小学{qtype}题，题目之间数据、情境必须不同。")
    user += (
        "\n【批量输出格式】\n"
        "严格输出一个 JSON 数组，数组元素为上述 JSON 对象，长度为 "
        f"{n}。不要输出任何其他文字。\n"
    )
    return system, user
