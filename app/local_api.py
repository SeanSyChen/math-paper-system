"""本地直连模式：不经过 HTTP，直接调用业务函数。

用途：在 Streamlit Community Cloud、单文件演示等无法同时启动 FastAPI 后端的场景下，
让前端页面与本地后端共用同一套业务逻辑。接口语义与 app/api.py 保持一致。
"""

from __future__ import annotations

import re

from . import api, config, db
from .exporter import export_docx, export_pdf, safe_filename


def _int(v):
    if v in (None, "", "全部"):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _str(v):
    return None if v in (None, "", "全部") else str(v)


def _one(pid) -> int:
    return int(re.search(r"(\d+)", str(pid)).group(1))


def get(path: str, params: dict | None = None):
    p = params or {}
    if path == "/api/health":
        return api.health()
    if path == "/api/meta":
        return api.meta()
    if path == "/api/stats":
        return api.stats()
    if path == "/api/knowledge":
        return api.knowledge(grade=_int(p.get("grade")), semester=_int(p.get("semester")),
                             domain=_str(p.get("domain")))
    if path == "/api/knowledge/tree":
        return api.knowledge_tree(grade=_int(p.get("grade")), semester=_int(p.get("semester")))
    if path == "/api/units":
        return api.units(grade=_int(p.get("grade")), semester=_int(p.get("semester")))
    if path == "/api/questions":
        return api.questions(limit=_int(p.get("limit")) or 200, qtype=_str(p.get("qtype")),
                             difficulty=_str(p.get("difficulty")), grade=_int(p.get("grade")),
                             knowledge_code=_str(p.get("knowledge_code")),
                             keyword=_str(p.get("keyword")))
    if path == "/api/papers":
        return api.papers(limit=_int(p.get("limit")) or 50)
    if re.fullmatch(r"/api/papers/\d+", path):
        return api.paper_detail(_one(path))
    raise ValueError(f"本地模式不支持的接口：GET {path}")


def post(path: str, payload: dict):
    if path == "/api/papers":
        return api.create_paper(api.PaperConfig(**payload))
    if path == "/api/papers/batch":
        return api.create_batch(api.BatchConfig(**payload))
    if path == "/api/papers/parse-intent":
        return api.parse_intent(api.ParseIntentRequest(**payload))
    if path == "/api/questions/preview":
        return api.preview_questions(api.PreviewRequest(**payload))
    raise ValueError(f"本地模式不支持的接口：POST {path}")


def delete(path: str) -> bool:
    if re.fullmatch(r"/api/questions/\d+", path):
        db.delete_question(_one(path))
        return True
    if re.fullmatch(r"/api/papers/\d+", path):
        db.delete_paper(_one(path))
        return True
    return False


def download(pid: int, fmt: str = "docx") -> bytes:
    paper = db.get_paper(pid)
    if not paper:
        raise ValueError("试卷不存在")
    path = config.EXPORT_DIR / safe_filename(paper.get("title") or "数学试卷", fmt)
    if fmt == "docx":
        export_docx(paper, path)
    else:
        export_pdf(paper, path)
    return path.read_bytes()
