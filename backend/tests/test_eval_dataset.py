from app.schemas.agent import TicketFields, missing_field_names
from app.services.answers import GeneratedAnswer
from evals.cases import QA_CASES, TICKET_CASES
from evals.scoring import expected_missing, judge_qa, judge_ticket, summarize


def test_fixed_set_covers_answer_refusal_and_field_rules():
    assert len(QA_CASES) >= 30
    assert len(TICKET_CASES) >= 20
    assert sum(case["label"] == "answer" for case in QA_CASES) >= 10
    assert sum(case["label"] == "insufficient" for case in QA_CASES) >= 10
    identifiers = [case["id"] for case in QA_CASES + TICKET_CASES]
    assert len(identifiers) == len(set(identifiers))
    for case in QA_CASES:
        assert 1 <= len(case["question"]) <= 300
        if case["label"] == "answer":
            assert case["gold_quotes"]
        else:
            assert case["gold_quotes"] == []
        for quote in case["gold_quotes"]:
            assert len(quote) >= 8
            assert any(quote in hit for hit in case["hits"])
    for case in TICKET_CASES:
        assert expected_missing(case["gold"]) == case["must_ask"]
        stated = "".join(case["messages"]) + "".join(
            str(value) for value in case["previous_draft"].values() if value
        )
        assert all(fact in stated for fact in case["facts"])


def test_guard_accepts_verbatim_gold_and_rejects_invented_quote():
    case = QA_CASES[0]
    accepted = GeneratedAnswer.model_validate(
        {
            "sufficient": True,
            "claims": [
                {
                    "text": "员工应在门户提交账号权限申请。",
                    "evidence": [{"source_id": 1, "quote": case["gold_quotes"][0]}],
                }
            ],
        }
    )
    assert judge_qa(case, accepted, guard=True)["task_correct"] is True
    invented = GeneratedAnswer.model_validate(
        {
            "sufficient": True,
            "claims": [
                {
                    "text": "按差旅制度提交报销即可。",
                    "evidence": [{"source_id": 1, "quote": "这是一段不在资料中的报销说明"}],
                }
            ],
        }
    )
    refused = next(item for item in QA_CASES if item["id"] == "Q19")
    guarded = judge_qa(refused, invented, guard=True)
    assert guarded["guard_rejected"] is True and guarded["task_correct"] is True
    loose = judge_qa(refused, invented, guard=False)
    assert loose["showed_claims"] is True and loose["task_correct"] is False
    missed = judge_qa(case, invented, guard=True)
    assert missed["task_correct"] is False


def test_empty_hits_skip_counts_as_refusal_without_output():
    empty = next(case for case in QA_CASES if case["id"] == "Q21")
    row = judge_qa(empty, None, guard=True, skipped=True)
    assert row["called_model"] is False and row["task_correct"] is True


def test_ticket_score_rejects_filled_gaps_and_accepts_stated_fields():
    stated = TicketFields(
        title="VPN账号未授权",
        description="个人电脑从今天早上无法连接 VPN，登录页提示账号未授权。",
        category="vpn",
        impact="individual",
        priority="medium",
    )
    assert judge_ticket(TICKET_CASES[0], stated)["task_correct"] is True
    padded = TicketFields(
        title="VPN无法登录",
        description="用户只说了一句 VPN 登不上，这里补写了没有陈述过的故障过程。",
        category="vpn",
        impact=None,
        priority="medium",
    )
    invented = judge_ticket(TICKET_CASES[1], padded)
    assert invented["task_correct"] is False and invented["invention_count"] == 2
    assert summarize([invented])["task_correct"] == 0


def test_short_title_is_still_missing():
    assert missing_field_names(
        TicketFields(title="太短", description=None, category="vpn", impact=None)
    ) == ["title", "description", "impact"]
