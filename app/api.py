"""FastAPI 接口层（业务逻辑层对外暴露的 REST 接口）。"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import config, db, llm, pipeline
from .constants import (DEFAULT_BLUEPRINT, DEFAULT_DIFFICULTY_RATIO, DIFFICULTIES, DOMAINS,
                        QUESTION_TYPES, STAGES)
from .exporter import export_docx, export_pdf, safe_filename
from .knowledge_data import POINT_MAP, list_units, stats as kp_stats

EXPORT_DIR = config.EXPORT_DIR


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="基于大模型的小学数学自动组卷系统", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


class PaperConfig(BaseModel):
    title: str = ""
    grade: int = 3
    semester: int = 1
    knowledge_codes: list[str] = Field(default_factory=list)
    type_counts: dict[str, int] = Field(
        default_factory=lambda: {t: v["count"] for t, v in DEFAULT_BLUEPRINT.items()})
    type_scores: dict[str, float] = Field(
        default_factory=lambda: {t: v["score"] for t, v in DEFAULT_BLUEPRINT.items()})
    difficulty_ratio: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_DIFFICULTY_RATIO))
    duration: int = 60
    provider: str = "mock"
    verify: bool = True
    extra_ratio: float = 0.4
    concurrency: int = 4
    pop_size: int = 40
    generations: int = 60
    seed: int | None = None
    stage: str = ""
    units: list[str] = Field(default_factory=list)


class BatchConfig(PaperConfig):
    variants: int = 2


class ParseIntentRequest(BaseModel):
    text: str
    provider: str = "mock"


class PreviewRequest(BaseModel):
    knowledge_code: str
    qtype: str = "选择"
    difficulty: str = "基础"
    n: int = 3
    provider: str = "mock"


class ValidateRequest(BaseModel):
    question: dict


@app.get("/api/health")
def health():
    return {"status": "ok", "provider": config.LLM_PROVIDER,
            "llm_ready": llm.available(config.LLM_PROVIDER)}


@app.get("/api/meta")
def meta():
    return {
        "question_types": QUESTION_TYPES,
        "difficulties": DIFFICULTIES,
        "domains": DOMAINS,
        "grades": [3, 4, 5, 6],
        "default_counts": {t: v["count"] for t, v in DEFAULT_BLUEPRINT.items()},
        "default_scores": {t: v["score"] for t, v in DEFAULT_BLUEPRINT.items()},
        "default_difficulty": DEFAULT_DIFFICULTY_RATIO,
        "provider": config.LLM_PROVIDER,
        "llm_ready": llm.available(config.LLM_PROVIDER),
        "provider_options": ["mock", "doubao", "openai"],
        "stages": {k: {"ratio": v["ratio"], "desc": v["desc"], "scope": v["scope"],
                       "type_bias": v["type_bias"]} for k, v in STAGES.items()},
        "knowledge": kp_stats(),
    }


@app.get("/api/units")
def units(grade: int | None = None, semester: int | None = None):
    return list_units(grade=grade, semester=semester)


@app.get("/api/knowledge")
def knowledge(grade: int | None = None, semester: int | None = None, domain: str | None = None):
    return db.list_knowledge(grade=grade, semester=semester, domain=domain)


@app.get("/api/knowledge/tree")
def knowledge_tree(grade: int | None = None, semester: int | None = None):
    return db.knowledge_tree(grade=grade, semester=semester)


@app.get("/api/stats")
def stats():
    s = db.stats()
    s["knowledge_stats"] = kp_stats()
    return s


@app.post("/api/questions/preview")
def preview_questions(req: PreviewRequest):
    try:
        return pipeline.preview_questions(req.knowledge_code, req.qtype, req.difficulty,
                                          req.n, req.provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/questions")
def questions(limit: int = 200, qtype: str | None = None, difficulty: str | None = None,
              grade: int | None = None, knowledge_code: str | None = None,
              keyword: str | None = None):
    return db.list_questions(limit=limit, qtype=qtype, difficulty=difficulty, grade=grade,
                             knowledge_code=knowledge_code, keyword=keyword)


@app.delete("/api/questions/{qid}")
def delete_question(qid: int):
    db.delete_question(qid)
    return {"ok": True}


@app.post("/api/questions/validate")
def validate(req: ValidateRequest):
    from .validator import validate_question
    q = req.question
    kp = POINT_MAP.get(q.get("knowledge_code", ""))
    return validate_question(q, kp, None)


@app.post("/api/papers/parse-intent")
def parse_intent(req: ParseIntentRequest):
    from . import intent
    try:
        return intent.parse_intent(req.text, provider=req.provider)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"需求解析失败：{exc}") from exc


@app.post("/api/papers")
def create_paper(cfg: PaperConfig):
    try:
        paper = pipeline.run_pipeline(cfg.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return paper


@app.post("/api/papers/batch")
def create_batch(cfg: BatchConfig):
    try:
        return pipeline.run_pipeline_batch(cfg.model_dump(), variants=cfg.variants)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/papers")
def papers(limit: int = 50):
    return db.list_papers(limit=limit)


@app.get("/api/papers/{pid}")
def paper_detail(pid: int):
    paper = db.get_paper(pid)
    if not paper:
        raise HTTPException(status_code=404, detail="试卷不存在")
    return paper


@app.delete("/api/papers/{pid}")
def remove_paper(pid: int):
    db.delete_paper(pid)
    return {"ok": True}


@app.get("/api/papers/{pid}/download")
def download(pid: int, fmt: str = Query("docx", pattern="^(docx|pdf)$")):
    paper = db.get_paper(pid)
    if not paper:
        raise HTTPException(status_code=404, detail="试卷不存在")
    title = paper.get("title") or "数学试卷"
    path = EXPORT_DIR / safe_filename(title, fmt)
    try:
        if fmt == "docx":
            export_docx(paper, path)
        else:
            export_pdf(paper, path)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"导出失败：{exc}") from exc
    media = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"
             if fmt == "docx" else "application/pdf")
    return FileResponse(str(path), media_type=media, filename=path.name)
