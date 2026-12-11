"""Compare vector, character-pair, and fused retrieval on the fixed passages."""

import json
import math
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import Settings
from app.services.embeddings import MODEL_ID, Embedder
from app.services.retrieval_fusion import LEXICAL_MIN, hybrid_order, lexical_score
from evals.cases import QA_CASES

RESULTS = Path(__file__).resolve().parent / "results"
MIN_VECTOR = 0.35
TOP_K = 5
DISTRACTORS = [
    "员工申请年假需提前在门户提交，由直属主管审批后生效。",
    "公司食堂每周更新菜单，员工用手机查看当天菜品。",
    "门禁卡遗失后到前台登记补办，补办不需要连接 VPN。",
    "差旅报销需上传发票，由财务主管在费用系统审批。",
    "投影仪没有信号时先检查 HDMI 线，这一步与账号权限无关。",
    "邮箱密码连续错误会锁定，解锁后登录的是邮箱，不是 VPN 客户端。",
    "新工位申请表交给行政，不经过 IT 门户的账号权限流程。",
    "客户合同模板存放在法务目录，制图软件许可证不能代替合同。",
    "期权归属以入职协议为准，与网络故障和硬件报修无关。",
    "育儿假材料交给人力资源，不在 VPN 帮助页说明。",
]


def cosine(left, right):
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return dot / (left_norm * right_norm)


def corpus():
    seen = []
    for case in QA_CASES:
        for passage in case["hits"]:
            if passage not in seen:
                seen.append(passage)
    for passage in DISTRACTORS:
        if passage not in seen:
            seen.append(passage)
    return seen


def _order(mode, vector_scores, lexical_scores):
    if mode == "vector":
        ranked = sorted(vector_scores, key=lambda item: (-vector_scores[item], item))
        return ranked[:TOP_K]
    if mode == "lexical":
        ranked = [
            item
            for item, score in sorted(lexical_scores.items(), key=lambda pair: (-pair[1], pair[0]))
            if score >= LEXICAL_MIN
        ]
        return ranked[:TOP_K]
    return hybrid_order(vector_scores, lexical_scores, top_k=TOP_K, min_vector=MIN_VECTOR)


def evaluate(embedder):
    passages = corpus()
    answer_cases = [case for case in QA_CASES if case["label"] == "answer"]
    doc_vectors = embedder.encode(passages, query=False)
    query_vectors = embedder.encode([case["question"] for case in answer_cases], query=True)
    modes = ("vector", "lexical", "hybrid")
    totals = {mode: {"hit_at_1": 0, "hit_at_5": 0, "recall_at_5": 0.0} for mode in modes}
    misses = {mode: [] for mode in modes}
    for case, query_vector in zip(answer_cases, query_vectors, strict=True):
        vector_scores = {
            passage: cosine(query_vector, doc_vector)
            for passage, doc_vector in zip(passages, doc_vectors, strict=True)
        }
        lexical_scores = {passage: lexical_score(case["question"], passage) for passage in passages}
        gold = set(case["hits"])
        for mode in modes:
            ordered = _order(mode, vector_scores, lexical_scores)
            found = [passage for passage in ordered if passage in gold]
            if ordered and ordered[0] in gold:
                totals[mode]["hit_at_1"] += 1
            else:
                misses[mode].append(case["id"])
            if found:
                totals[mode]["hit_at_5"] += 1
            totals[mode]["recall_at_5"] += len(set(found)) / len(gold)
    count = len(answer_cases)
    summary = {}
    for mode, raw in totals.items():
        summary[mode] = {
            "hit_at_1": raw["hit_at_1"] / count,
            "hit_at_5": raw["hit_at_5"] / count,
            "recall_at_5": raw["recall_at_5"] / count,
            "hit_at_1_count": raw["hit_at_1"],
            "hit_at_5_count": raw["hit_at_5"],
            "misses_at_1": misses[mode],
        }
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "model": MODEL_ID,
        "corpus": len(passages),
        "answer_cases": count,
        "top_k": TOP_K,
        "min_vector": MIN_VECTOR,
        "lexical_min": LEXICAL_MIN,
        "note": "金标是该题提供的原文片段。语料还包含其余样本片段和易混干扰句。这不是线上召回率。",
        "modes": summary,
    }


def run_retrieval_eval():
    settings = Settings()
    embedder = Embedder(settings.embedding_cache, local_only=True)
    report = evaluate(embedder)
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / "retrieval-latest.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report, path


def render(report):
    lines = [
        f"检索对照：{report['answer_cases']} 条应回答样本，语料 {report['corpus']} 段。",
        "Hit 表示前 N 名里至少有一条金标原文。",
        "",
    ]
    for mode, summary in report["modes"].items():
        lines.append(
            f"  {mode}: Hit@1 {summary['hit_at_1_count']}/{report['answer_cases']}"
            f" = {summary['hit_at_1']:.1%}，"
            f"Hit@5 {summary['hit_at_5_count']}/{report['answer_cases']}"
            f" = {summary['hit_at_5']:.1%}，"
            f"Recall@5 {summary['recall_at_5']:.1%}"
        )
    return "\n".join(lines)
