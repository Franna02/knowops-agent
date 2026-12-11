"""Lexical overlap and reciprocal-rank fusion. Authorization filtering stays outside."""

import re

RRF_K = 60
LEXICAL_MIN = 0.2
CANDIDATES = 20
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{1,}")


def terms(text: str) -> set[str]:
    """CJK character pairs plus Latin or digit tokens. No Chinese word segmenter."""
    found = {match.group(0).lower() for match in _WORD.finditer(text)}
    chars = [char for char in text if "\u4e00" <= char <= "\u9fff"]
    found.update(left + right for left, right in zip(chars, chars[1:], strict=False))
    return found


def lexical_score(query: str, content: str) -> float:
    wanted = terms(query)
    if not wanted:
        return 0.0
    return len(wanted & terms(content)) / len(wanted)


def hybrid_order(vector_scores, lexical_scores, *, top_k, min_vector):
    """Fuse two ranked lists. Vector scores below min_vector stay out of that list."""
    vector_rank = [
        item
        for item, score in sorted(
            ((item, score) for item, score in vector_scores.items() if score >= min_vector),
            key=lambda pair: (-pair[1], pair[0]),
        )[:CANDIDATES]
    ]
    lexical_rank = [
        item
        for item, score in sorted(
            ((item, score) for item, score in lexical_scores.items() if score >= LEXICAL_MIN),
            key=lambda pair: (-pair[1], pair[0]),
        )[:CANDIDATES]
    ]
    fused = {}
    for ranking in (vector_rank, lexical_rank):
        for rank, item in enumerate(ranking, start=1):
            fused[item] = fused.get(item, 0.0) + 1 / (RRF_K + rank)
    return sorted(
        fused,
        key=lambda item: (
            -fused[item],
            -vector_scores.get(item, -1.0),
            -lexical_scores.get(item, 0.0),
            item,
        ),
    )[:top_k]
