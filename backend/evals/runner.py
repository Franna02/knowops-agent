"""Run the current prompts and a loose baseline on the same fixed samples."""

import json
from datetime import UTC, datetime
from pathlib import Path

from app.api.routes.agent import EXTRACT
from app.schemas.agent import TicketFields
from app.services.answers import SYSTEM, ModelFailure
from evals.cases import QA_CASES, TICKET_CASES
from evals.prompts import QA_BASELINE, TICKET_BASELINE
from evals.scoring import judge_qa, judge_ticket, summarize

RESULTS = Path(__file__).resolve().parent / "results"
RUBRIC = (
    "问答标签只针对该条样本给出的片段，不代表全库一定没有答案。"
    "当前策略在没有片段时不调用模型；有片段时必须通过逐字引用校验，并且引用与金标原文重叠。"
    "资料不足时，未展示结论即算正确，引用校验拒绝也算正确拒答。"
    "宽松基线仍会调用模型，且不核对引用；只有模型自己返回空结论才算拒答。"
    "报修按类别、影响范围、优先级精确匹配，该空的标题或描述被填上算编造，用户原话中的事实必须出现。"
    "模型无输出或返回无法解析时记为不正确，不记为拒答成功。"
)


def _qa_failure(case, code):
    row = judge_qa(case, None, guard=False)
    row["error_code"] = code
    row["called_model"] = True
    row["task_correct"] = False
    return row


def _ticket_failure(case, code):
    row = judge_ticket(case, None, error_code=code)
    row["called_model"] = True
    row["task_correct"] = False
    return row


async def _generate(generator, *args, **kwargs):
    last = None
    for _ in range(2):
        try:
            return await generator.generate(*args, **kwargs)
        except ModelFailure as exc:
            last = exc
            if exc.code not in {"model_timeout", "model_unavailable"}:
                raise
    raise last


async def evaluate_qa(generator, case, condition):
    if condition == "current" and not case["hits"]:
        return judge_qa(case, None, guard=True, skipped=True)
    system = SYSTEM if condition == "current" else QA_BASELINE
    try:
        generated = await _generate(
            generator,
            case["question"],
            [{"content": hit} for hit in case["hits"]],
            system=system,
        )
    except ModelFailure as exc:
        return _qa_failure(case, exc.code)
    row = judge_qa(case, generated, guard=condition == "current")
    row["output"] = generated.model_dump()
    return row


async def evaluate_ticket(generator, case, condition):
    system = EXTRACT if condition == "current" else TICKET_BASELINE
    payload = json.dumps(
        {"previous_draft": case["previous_draft"], "user_messages": case["messages"]},
        ensure_ascii=False,
    )
    try:
        fields = await _generate(generator, payload, [], output_type=TicketFields, system=system)
    except ModelFailure as exc:
        return _ticket_failure(case, exc.code)
    row = judge_ticket(case, fields)
    row["output"] = fields.model_dump()
    return row


def qa_breakdown(rows):
    summary = summarize(rows)
    summary["false_accept"] = sum(
        row["label"] == "insufficient" and row["showed_claims"] for row in rows
    )
    summary["false_refuse"] = sum(
        row["label"] == "answer" and not row["task_correct"] for row in rows
    )
    summary["guard_rejected"] = sum(bool(row.get("guard_rejected")) for row in rows)
    summary["model_calls"] = sum(row["called_model"] for row in rows)
    return summary


def ticket_breakdown(rows):
    summary = summarize(rows)
    summary["enum_correct"] = sum(row["enum_correct"] for row in rows)
    summary["invented_cases"] = sum(row["invention_count"] > 0 for row in rows)
    summary["followup_correct"] = sum(row["followup_correct"] for row in rows)
    return summary


async def run_eval(generator, *, limit=None, suite="all"):
    qa_cases = QA_CASES if limit is None else QA_CASES[:limit]
    ticket_cases = TICKET_CASES if limit is None else TICKET_CASES[:limit]
    report = {
        "created_at": datetime.now(UTC).isoformat(),
        "rubric": RUBRIC,
        "samples": {"qa": len(qa_cases), "ticket": len(ticket_cases)},
        "conditions": {},
        "rows": [],
    }
    if suite in {"all", "qa"}:
        report["conditions"]["qa"] = {}
        for condition in ("current", "baseline"):
            rows = []
            for case in qa_cases:
                row = await evaluate_qa(generator, case, condition)
                rows.append(row)
                mark = "ok" if row["task_correct"] else "miss"
                print(f"qa {condition} {case['id']} {mark}", flush=True)
            report["conditions"]["qa"][condition] = qa_breakdown(rows)
            report["rows"].extend({"suite": "qa", "condition": condition, **row} for row in rows)
    if suite in {"all", "ticket"}:
        report["conditions"]["ticket"] = {}
        for condition in ("current", "baseline"):
            rows = []
            for case in ticket_cases:
                row = await evaluate_ticket(generator, case, condition)
                rows.append(row)
                print(
                    f"ticket {condition} {case['id']} {'ok' if row['task_correct'] else 'miss'}",
                    flush=True,
                )
            report["conditions"]["ticket"][condition] = ticket_breakdown(rows)
            report["rows"].extend(
                {"suite": "ticket", "condition": condition, **row} for row in rows
            )
    return report


def write_report(report):
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS / f"{stamp}.json"
    text = json.dumps(report, ensure_ascii=False, indent=2)
    path.write_text(text, encoding="utf-8")
    (RESULTS / "latest.json").write_text(text, encoding="utf-8")
    return path


def render(report):
    lines = [
        "固定样本对照。分母是全部样本，模型报错算不正确。",
        "这是这批评测样本上的结果，不是线上准确率。",
        "",
    ]
    for suite, conditions in report["conditions"].items():
        lines.append(suite)
        for name, summary in conditions.items():
            accuracy = summary["task_accuracy"]
            percent = "n/a" if accuracy is None else f"{accuracy:.1%}"
            lines.append(
                f"  {name}: {summary['task_correct']}/{summary['n']} = {percent}，"
                f"调用失败 {summary['errors']}"
            )
    return "\n".join(lines)
