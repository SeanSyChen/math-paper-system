"""SQLite 数据层：知识点、试题、试卷、试卷题目、实验记录。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Iterable

from . import config
from .knowledge_data import ALL_POINTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_points (
    code TEXT PRIMARY KEY,
    grade INTEGER NOT NULL,
    semester INTEGER NOT NULL,
    grade_text TEXT NOT NULL,
    domain TEXT NOT NULL,
    unit TEXT NOT NULL,
    unit_no INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    keywords TEXT NOT NULL,
    types TEXT NOT NULL,
    family TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    stem TEXT NOT NULL,
    options TEXT DEFAULT '[]',
    answer TEXT NOT NULL,
    analysis TEXT DEFAULT '',
    knowledge_code TEXT DEFAULT '',
    knowledge_name TEXT DEFAULT '',
    difficulty TEXT DEFAULT '基础',
    grade INTEGER DEFAULT 0,
    semester INTEGER DEFAULT 0,
    domain TEXT DEFAULT '',
    score REAL DEFAULT 2,
    answer_expression TEXT DEFAULT '',
    source TEXT DEFAULT 'mock',
    provider TEXT DEFAULT '',
    quality REAL DEFAULT 0,
    checks TEXT DEFAULT '[]',
    passed INTEGER DEFAULT 1,
    created_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    grade INTEGER,
    semester INTEGER,
    total_score REAL DEFAULT 0,
    duration INTEGER DEFAULT 60,
    config TEXT DEFAULT '{}',
    metrics TEXT DEFAULT '{}',
    provider TEXT DEFAULT '',
    created_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS paper_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    section TEXT NOT NULL,
    seq INTEGER NOT NULL,
    score REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    payload TEXT DEFAULT '{}',
    created_at TEXT DEFAULT ''
);
"""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(force: bool = False) -> None:
    if force and config.DB_PATH.exists():
        config.DB_PATH.unlink()
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        cur = conn.execute("SELECT COUNT(*) AS c FROM knowledge_points")
        if cur.fetchone()["c"] == 0:
            _seed_knowledge(conn)
        conn.commit()
    finally:
        conn.close()


def _seed_knowledge(conn: sqlite3.Connection) -> None:
    rows = [(
        p["code"], p["grade"], p["semester"], p["grade_text"], p["domain"], p["unit"],
        p["unit_no"], p["name"], p["description"], json.dumps(p["keywords"], ensure_ascii=False),
        json.dumps(p["types"], ensure_ascii=False), p["family"],
    ) for p in ALL_POINTS]
    conn.executemany(
        "INSERT OR REPLACE INTO knowledge_points VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)


# ----------------------------- 知识点 -----------------------------
def list_knowledge(grade=None, semester=None, domain=None) -> list[dict]:
    sql = "SELECT * FROM knowledge_points WHERE 1=1"
    args: list = []
    if grade:
        sql += " AND grade=?"
        args.append(grade)
    if semester:
        sql += " AND semester=?"
        args.append(semester)
    if domain:
        sql += " AND domain=?"
        args.append(domain)
    sql += " ORDER BY grade, semester, unit_no, code"
    conn = connect()
    try:
        rows = [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()
    for r in rows:
        r["keywords"] = json.loads(r["keywords"])
        r["types"] = json.loads(r["types"])
    return rows


def knowledge_tree(grade=None, semester=None) -> list[dict]:
    rows = list_knowledge(grade=grade, semester=semester)
    tree: dict = {}
    for r in rows:
        g = tree.setdefault(r["grade_text"], {"grade": r["grade"], "semester": r["semester"],
                                             "units": {}})
        u = g["units"].setdefault(r["unit"], {"unit": r["unit"], "domain": r["domain"],
                                             "points": []})
        u["points"].append({"code": r["code"], "name": r["name"], "domain": r["domain"],
                            "types": r["types"], "keywords": r["keywords"]})
    return list(tree.values())


# ----------------------------- 试题 -----------------------------
def insert_question(q: dict) -> int:
    conn = connect()
    try:
        cur = conn.execute(
            """INSERT INTO questions
            (type, stem, options, answer, analysis, knowledge_code, knowledge_name, difficulty,
             grade, semester, domain, score, answer_expression, source, provider, quality,
             checks, passed, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                q.get("type", ""), q.get("stem", ""),
                json.dumps(q.get("options", []), ensure_ascii=False),
                str(q.get("answer", "")), q.get("analysis", ""),
                q.get("knowledge_code", ""), q.get("knowledge_name", ""),
                q.get("difficulty", "基础"), int(q.get("grade", 0) or 0),
                int(q.get("semester", 0) or 0), q.get("domain", ""),
                float(q.get("score", 2) or 2), q.get("answer_expression", ""),
                q.get("source", "mock"), q.get("provider", ""),
                float(q.get("quality", 0) or 0),
                json.dumps(q.get("checks", []), ensure_ascii=False),
                1 if q.get("passed", True) else 0, now(),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _row_to_question(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["options"] = json.loads(d.get("options") or "[]")
    d["checks"] = json.loads(d.get("checks") or "[]")
    d["passed"] = bool(d.get("passed"))
    return d


def list_questions(limit=200, qtype=None, difficulty=None, grade=None, knowledge_code=None,
                   keyword=None) -> list[dict]:
    sql = "SELECT * FROM questions WHERE 1=1"
    args: list = []
    if qtype:
        sql += " AND type=?"
        args.append(qtype)
    if difficulty:
        sql += " AND difficulty=?"
        args.append(difficulty)
    if grade:
        sql += " AND grade=?"
        args.append(grade)
    if knowledge_code:
        sql += " AND knowledge_code=?"
        args.append(knowledge_code)
    if keyword:
        sql += " AND (stem LIKE ? OR knowledge_name LIKE ?)"
        args += [f"%{keyword}%", f"%{keyword}%"]
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    conn = connect()
    try:
        return [_row_to_question(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def get_question(qid: int) -> dict | None:
    conn = connect()
    try:
        r = conn.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone()
        return _row_to_question(r) if r else None
    finally:
        conn.close()


def delete_question(qid: int) -> None:
    conn = connect()
    try:
        conn.execute("DELETE FROM questions WHERE id=?", (qid,))
        conn.commit()
    finally:
        conn.close()


# ----------------------------- 试卷 -----------------------------
def insert_paper(paper: dict, items: Iterable[dict]) -> int:
    conn = connect()
    try:
        cur = conn.execute(
            """INSERT INTO papers (title, grade, semester, total_score, duration, config,
               metrics, provider, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                paper.get("title", "小学数学试卷"), paper.get("grade", 0),
                paper.get("semester", 0), float(paper.get("total_score", 0) or 0),
                int(paper.get("duration", 60) or 60),
                json.dumps(paper.get("config", {}), ensure_ascii=False),
                json.dumps(paper.get("metrics", {}), ensure_ascii=False),
                paper.get("provider", ""), now(),
            ),
        )
        pid = int(cur.lastrowid)
        for it in items:
            conn.execute(
                "INSERT INTO paper_items (paper_id, question_id, section, seq, score) "
                "VALUES (?,?,?,?,?)",
                (pid, it["question_id"], it["section"], it["seq"], float(it.get("score", 0))))
        conn.commit()
        return pid
    finally:
        conn.close()


def list_papers(limit=50) -> list[dict]:
    conn = connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM papers ORDER BY id DESC LIMIT ?", (int(limit),))]
    finally:
        conn.close()
    for r in rows:
        r["metrics"] = json.loads(r["metrics"] or "{}")
        r["config"] = json.loads(r["config"] or "{}")
    return rows


def get_paper(pid: int) -> dict | None:
    conn = connect()
    try:
        r = conn.execute("SELECT * FROM papers WHERE id=?", (pid,)).fetchone()
        if not r:
            return None
        paper = dict(r)
        paper["metrics"] = json.loads(paper["metrics"] or "{}")
        paper["config"] = json.loads(paper["config"] or "{}")
        items = [dict(x) for x in conn.execute(
            "SELECT * FROM paper_items WHERE paper_id=? ORDER BY seq", (pid,))]
        paper["items"] = items
    finally:
        conn.close()

    sections: dict = {}
    for it in paper["items"]:
        q = get_question(it["question_id"])
        if not q:
            continue
        q["score"] = it["score"]
        sections.setdefault(it["section"], []).append(q)
    paper["sections"] = sections
    return paper


def delete_paper(pid: int) -> None:
    conn = connect()
    try:
        conn.execute("DELETE FROM paper_items WHERE paper_id=?", (pid,))
        conn.execute("DELETE FROM papers WHERE id=?", (pid,))
        conn.commit()
    finally:
        conn.close()


# ----------------------------- 统计 -----------------------------
def stats() -> dict:
    conn = connect()
    try:
        total_q = conn.execute("SELECT COUNT(*) c FROM questions").fetchone()["c"]
        passed_q = conn.execute(
            "SELECT COUNT(*) c FROM questions WHERE passed=1").fetchone()["c"]
        total_p = conn.execute("SELECT COUNT(*) c FROM papers").fetchone()["c"]
        total_k = conn.execute("SELECT COUNT(*) c FROM knowledge_points").fetchone()["c"]
        by_type = {r["type"]: r["c"] for r in conn.execute(
            "SELECT type, COUNT(*) c FROM questions GROUP BY type")}
        by_diff = {r["difficulty"]: r["c"] for r in conn.execute(
            "SELECT difficulty, COUNT(*) c FROM questions GROUP BY difficulty")}
        by_domain = {r["domain"]: r["c"] for r in conn.execute(
            "SELECT domain, COUNT(*) c FROM questions GROUP BY domain")}
        avg_q = conn.execute(
            "SELECT AVG(quality) a FROM questions WHERE passed=1").fetchone()["a"] or 0
    finally:
        conn.close()
    return {
        "knowledge_points": total_k,
        "questions": total_q,
        "questions_passed": passed_q,
        "pass_rate": round(passed_q / total_q * 100, 1) if total_q else 0.0,
        "avg_quality": round(float(avg_q), 1),
        "papers": total_p,
        "by_type": by_type,
        "by_difficulty": by_diff,
        "by_domain": by_domain,
    }


def log_experiment(name: str, payload: dict) -> int:
    conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO experiments (name, payload, created_at) VALUES (?,?,?)",
            (name, json.dumps(payload, ensure_ascii=False), now()))
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    print(stats())
