"""混合智能组卷：遗传算法（GA）多约束求解。

染色体编码：按题型分段，每段存放该题型选中的候选题下标（长度 = 题量）。
适应度函数综合考虑：知识点覆盖率、难度分布偏差、试题质量、总分偏差、知识点重复度。
"""

from __future__ import annotations

import random

from .constants import DIFFICULTIES


def _unique_ratio(items: list[dict]) -> float:
    if not items:
        return 0.0
    codes = [it.get("knowledge_code") or it.get("knowledge_name") for it in items]
    return len(set(codes)) / len(codes)


class PaperGA:
    def __init__(self, pool: list[dict], blueprint: dict, target_kp: list[str],
                 difficulty_ratio: dict, pop_size: int = 40, generations: int = 60,
                 mutation_rate: float = 0.15, elite: int = 2, seed: int | None = None):
        self.rng = random.Random(seed)
        self.blueprint = blueprint
        self.types = [t for t in blueprint if blueprint[t]["count"] > 0]
        self.by_type = {t: [q for q in pool if q["type"] == t] for t in self.types}
        self.target_score = sum(blueprint[t]["count"] * blueprint[t]["score"] for t in self.types)
        self.target_kp = set(target_kp)
        self.difficulty_ratio = difficulty_ratio
        self.pop_size = max(8, pop_size)
        self.generations = max(5, generations)
        self.mutation_rate = mutation_rate
        self.elite = elite
        self.history: list[float] = []
        self.capacity = {t: len(self.by_type[t]) for t in self.types}
        self.shortage = {t: blueprint[t]["count"] - self.capacity[t]
                         for t in self.types if blueprint[t]["count"] > self.capacity[t]}

    # ----------------------------- 编码 -----------------------------
    def _random_chromosome(self) -> dict:
        chrom = {}
        for t in self.types:
            need = self.blueprint[t]["count"]
            pool = self.by_type[t]
            idxs = self.rng.sample(range(len(pool)), min(need, len(pool)))
            while len(idxs) < need:  # 题量不足时允许重复，适应度会惩罚
                idxs.append(self.rng.randrange(len(pool)))
            chrom[t] = idxs
        return chrom

    def _items(self, chrom: dict) -> list[dict]:
        items = []
        for t in self.types:
            pool = self.by_type[t]
            score = self.blueprint[t]["score"]
            for i in chrom[t]:
                q = dict(pool[i % len(pool)])
                q["score"] = score
                items.append(q)
        return items

    # ----------------------------- 适应度 -----------------------------
    def fitness(self, chrom: dict) -> tuple[float, dict]:
        items = self._items(chrom)
        if not items:
            return 0.0, {}

        total = sum(it.get("score", 0) for it in items) or 1
        weighted = {d: 0.0 for d in DIFFICULTIES}
        for it in items:
            weighted[it.get("difficulty", "基础")] = (
                weighted.get(it.get("difficulty", "基础"), 0.0) + it.get("score", 0))
        diff_dev = sum(abs(weighted[d] / total - self.difficulty_ratio.get(d, 0))
                       for d in DIFFICULTIES) / 2
        diff_fit = max(0.0, 1 - diff_dev)

        codes = {it.get("knowledge_code") for it in items if it.get("knowledge_code")}
        target_n = min(len(self.target_kp), len(items)) if self.target_kp else len(items)
        coverage = len(codes & self.target_kp) / target_n if target_n else 1.0
        coverage = min(1.0, coverage)

        quality = sum(it.get("quality", 60) for it in items) / len(items) / 100
        diversity = _unique_ratio(items)

        score = (0.32 * coverage + 0.28 * diff_fit + 0.20 * quality + 0.20 * diversity)
        detail = {
            "coverage": round(coverage, 3),
            "difficulty_fit": round(diff_fit, 3),
            "quality": round(quality, 3),
            "diversity": round(diversity, 3),
            "total_score": total,
        }
        return round(score, 5), detail

    # ----------------------------- 遗传操作 -----------------------------
    def _crossover(self, a: dict, b: dict) -> dict:
        child = {}
        for t in self.types:
            cut = self.rng.randrange(1, max(2, len(a[t])))
            gene = a[t][:cut]
            for g in b[t]:
                if len(gene) >= len(a[t]):
                    break
                if g not in gene:
                    gene.append(g)
            pool = self.by_type[t]
            while len(gene) < len(a[t]):
                cand = self.rng.randrange(len(pool))
                if cand not in gene:
                    gene.append(cand)
                elif len(set(gene)) >= len(pool):
                    gene.append(cand)
            child[t] = gene
        return child

    def _mutate(self, chrom: dict) -> dict:
        for t in self.types:
            if self.rng.random() > self.mutation_rate:
                continue
            pool = self.by_type[t]
            if len(pool) <= 1:
                continue
            pos = self.rng.randrange(len(chrom[t]))
            unused = [i for i in range(len(pool)) if i not in chrom[t]]
            chrom[t][pos] = self.rng.choice(unused) if unused else self.rng.randrange(len(pool))
        return chrom

    def _tournament(self, scored: list[tuple[float, dict]]) -> dict:
        k = min(3, len(scored))
        contenders = self.rng.sample(scored, k)
        return max(contenders, key=lambda x: x[0])[1]

    # ----------------------------- 主流程 -----------------------------
    def solve(self) -> dict:
        if any(not self.by_type[t] for t in self.types):
            empty = [t for t in self.types if not self.by_type[t]]
            return {"chromosome": {}, "items": [], "fitness": 0.0, "detail": {},
                    "history": [], "error": f"以下题型无可用的合格候选题：{'、'.join(empty)}"}

        scored = []
        for _ in range(self.pop_size):
            c = self._random_chromosome()
            scored.append((self.fitness(c)[0], c))
        scored.sort(key=lambda x: x[0], reverse=True)

        for _ in range(self.generations):
            new_pop = [c for _, c in scored[:self.elite]]
            while len(new_pop) < self.pop_size:
                p1 = self._tournament(scored)
                p2 = self._tournament(scored)
                child = self._crossover(p1, p2)
                child = self._mutate(child)
                new_pop.append(child)
            scored = sorted(((self.fitness(c)[0], c) for c in new_pop),
                            key=lambda x: x[0], reverse=True)
            self.history.append(round(scored[0][0], 4))

        best_fit, best = scored[0]
        items = self._items(best)
        return {"chromosome": best, "items": items, "fitness": best_fit,
                "detail": self.fitness(best)[1], "history": self.history,
                "shortage": self.shortage}


def random_assembly(pool: list[dict], blueprint: dict, seed: int | None = None) -> list[dict]:
    """传统随机抽题组卷（对照组）。"""
    rng = random.Random(seed)
    items = []
    for t, cfg in blueprint.items():
        cand = [q for q in pool if q["type"] == t]
        if not cand:
            continue
        for q in rng.sample(cand, min(cfg["count"], len(cand))):
            items.append(q)
    return items


def greedy_assembly(pool: list[dict], blueprint: dict, target_kp: list[str]) -> list[dict]:
    """贪心组卷（按知识点覆盖优先，作为第二个对照组）。"""
    items = []
    used_kp: set = set()
    for t, cfg in blueprint.items():
        cand = [q for q in pool if q["type"] == t]
        cand.sort(key=lambda q: (q.get("knowledge_code") in used_kp, -q.get("quality", 0)))
        picked = cand[:cfg["count"]]
        for q in picked:
            used_kp.add(q.get("knowledge_code"))
        items += picked
    return items
