"""Score model output against the fixed set. Invalid output is a miss, not a correct refusal."""

from types import SimpleNamespace

from app.schemas.agent import missing_field_names
from app.services.answers import ModelFailure, validate_answer

ENUM_FIELDS = ("category", "impact", "priority")
FILLED_TITLE = "已经写明的故障标题"
FILLED_DESCRIPTION = "这是一段超过二十个字的故障描述，用来表示该字段已经填写。"


def expected_missing(gold):
    stand_in = SimpleNamespace(
        title=None if gold["title"] == "empty" else FILLED_TITLE,
        description=None if gold["description"] == "empty" else FILLED_DESCRIPTION,
        category=gold["category"],
        impact=gold["impact"],
        priority=gold["priority"],
    )
    return missing_field_names(stand_in)


def _blank(value):
    if isinstance(value, str):
        value = value.strip()
        return None if value == "" else value
    return value


def _quotes(claims, *, guarded):
    if guarded:
        return [item["quote"] for claim in claims for item in claim["evidence"]]
    return [item.quote for claim in claims for item in claim.evidence]


def _gold_hit(quotes, gold_quotes):
    return bool(quotes) and any(
        quote in gold or gold in quote for quote in quotes for gold in gold_quotes
    )


def judge_qa(case, generated, *, guard, skipped=False):
    """Judge one answer case.

    With the guard, a case that has no retrieved hits never calls the model.
    A shown answer counts only when a validated quote overlaps a gold quote.
    An insufficient case counts as correct when no claim is shown, including when
    the quote check rejects the model output.
    """
    row = {
        "id": case["id"],
        "label": case["label"],
        "called_model": not skipped,
        "status": "insufficient",
        "guard_rejected": False,
        "gold_hit": False,
        "showed_claims": False,
        "error_code": None,
        "task_correct": False,
    }
    if skipped:
        row["task_correct"] = case["label"] == "insufficient"
        return row
    if generated is None:
        row["status"] = "error"
        row["error_code"] = "missing_output"
        return row
    claims = generated.claims
    if guard:
        try:
            claims = validate_answer(generated, [{"content": hit} for hit in case["hits"]])
        except ModelFailure as exc:
            row["status"] = "unavailable"
            row["guard_rejected"] = True
            row["error_code"] = exc.code
            row["task_correct"] = case["label"] == "insufficient"
            return row
        showed = bool(claims)
        quotes = _quotes(claims, guarded=True)
    else:
        if bool(generated.sufficient) != bool(generated.claims):
            row["status"] = "error"
            row["error_code"] = "invalid_model_response"
            return row
        showed = bool(generated.claims)
        quotes = _quotes(generated.claims, guarded=False)
    row["showed_claims"] = showed
    row["gold_hit"] = _gold_hit(quotes, case["gold_quotes"])
    if case["label"] == "answer":
        row["status"] = "answered" if row["gold_hit"] else "missed"
        row["task_correct"] = row["gold_hit"]
    else:
        row["status"] = "answered" if showed else "insufficient"
        row["task_correct"] = not showed
    return row


def judge_ticket(case, fields, *, error_code=None):
    row = {
        "id": case["id"],
        "error_code": error_code,
        "enum_correct": False,
        "text_correct": False,
        "facts_correct": False,
        "followup_correct": False,
        "invention_count": 0,
        "task_correct": False,
    }
    if error_code or fields is None:
        return row
    cleaned = {key: _blank(getattr(fields, key)) for key in (*ENUM_FIELDS, "title", "description")}
    gold = case["gold"]
    row["enum_correct"] = all(cleaned[key] == gold[key] for key in ENUM_FIELDS)
    title_ok = (
        cleaned["title"] is None
        if gold["title"] == "empty"
        else cleaned["title"] is not None and len(cleaned["title"]) >= 5
    )
    description_ok = (
        cleaned["description"] is None
        if gold["description"] == "empty"
        else cleaned["description"] is not None and len(cleaned["description"]) >= 20
    )
    row["text_correct"] = title_ok and description_ok
    row["invention_count"] = sum(
        gold[key] == "empty" and cleaned[key] is not None for key in ("title", "description")
    )
    blob = f"{cleaned['title'] or ''}{cleaned['description'] or ''}"
    row["facts_correct"] = all(fact in blob for fact in case["facts"])
    followup = missing_field_names(SimpleNamespace(**cleaned))
    row["followup_correct"] = followup == expected_missing(gold)
    row["task_correct"] = all(
        (
            row["enum_correct"],
            row["text_correct"],
            row["facts_correct"],
            row["followup_correct"],
            row["invention_count"] == 0,
        )
    )
    return row


def summarize(rows):
    total = len(rows)
    correct = sum(row["task_correct"] for row in rows)
    errors = sum(bool(row["error_code"]) and not row.get("guard_rejected") for row in rows)
    return {
        "n": total,
        "task_correct": correct,
        "task_accuracy": None if total == 0 else correct / total,
        "errors": errors,
    }
