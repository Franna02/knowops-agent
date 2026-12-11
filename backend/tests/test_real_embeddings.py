"""Optional real CPU model smoke test; no inference doubles or network downloads."""

import os

import pytest

from app.core.config import Settings
from app.services.embeddings import DIMENSIONS, Embedder


@pytest.mark.skipif(os.getenv("KNOWOPS_RUN_MODEL_TESTS") != "1", reason="Requires prepared model")
def test_real_chinese_retrieval_ranks_password_guide_before_invoice():
    model = Embedder(Settings().embedding_cache)
    documents = model.encode(
        [
            "忘记 VPN 密码时，请联系 IT 服务台核验身份后重置账号密码。",
            "差旅报销需要上传发票，填写费用明细并提交给财务审核。",
            "会议室使用完毕请关闭投影仪与空调。",
        ]
    )
    query = model.encode(["VPN 登录密码忘了怎么办？"], query=True)[0]
    assert len(query) == DIMENSIONS
    scores = [sum(a * b for a, b in zip(query, doc, strict=True)) for doc in documents]
    assert max(range(len(scores)), key=scores.__getitem__) == 0
