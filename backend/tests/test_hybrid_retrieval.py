from app.services.retrieval_fusion import hybrid_order, lexical_score, terms


def test_terms_keep_latin_tokens_and_cjk_pairs():
    found = terms("VPN 配置名称 Corp-VPN")
    assert "vpn" in found
    assert "corp-vpn" in found
    assert "配置" in found and "名称" in found


def test_lexical_score_prefers_the_passage_that_repeats_the_query():
    query = "公司 VPN 配置名称必须是什么"
    matched = lexical_score(query, "公司 VPN 仅允许安装官方客户端，配置名称必须是 Corp-VPN。")
    other = lexical_score(query, "显示器无法点亮时，先更换电源线，再更换视频线。")
    assert matched > other
    assert other < 0.2


def test_hybrid_keeps_a_keyword_hit_the_vector_threshold_drops():
    vector = {"semantic": 0.9, "keyword": 0.1}
    lexical = {"semantic": 0.0, "keyword": 0.85}
    assert hybrid_order(vector, lexical, top_k=1, min_vector=0.35) == ["semantic"]
    fused = hybrid_order(vector, lexical, top_k=2, min_vector=0.35)
    assert fused[0] == "semantic"
    assert "keyword" in fused
    vector_only = [
        item for item, score in sorted(vector.items(), key=lambda pair: -pair[1]) if score >= 0.35
    ]
    assert "keyword" not in vector_only
