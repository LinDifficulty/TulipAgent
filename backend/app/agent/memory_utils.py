"""记忆相关性评分 — 基于字符 n-gram 的轻量检索排序

中文场景不依赖分词器：用字符 bigram + unigram 的重叠度衡量
查询与记忆内容的相似度，用于 agent 上下文注入和 recall 工具排序。
"""

# 记忆注入与 recall 共用的参数，避免两条路径行为不一致
MAX_MEMORY_CONTEXT = 10        # 最多返回的上下文记忆条数
MIN_RELEVANCE_SCORE = 0.05     # 相关记忆最低分（满分 1.0），低于则视为无关
FALLBACK_MEMORY_COUNT = 5      # 无相关命中时退回最近 N 条


def _char_ngrams(text: str) -> set[str]:
    """字符 bigram 集合，并包含 unigram 以兜底单字查询"""
    text = (text or "").strip().lower()
    if not text:
        return set()
    return {text[i : i + 2] for i in range(len(text) - 1)} | set(text)


def score_memory_relevance(query: str, content: str, keywords: str | None = None) -> float:
    """计算记忆与查询的相关性分数（>= 0）。

    以查询词在记忆内容中的覆盖率为主，关键词命中给 1.2 倍加权。
    分数为 0 表示无任何字符重叠。
    """
    q_ngrams = _char_ngrams(query)
    if not q_ngrams:
        return 0.0

    c_ngrams = _char_ngrams(content)
    score = len(q_ngrams & c_ngrams) / len(q_ngrams) if c_ngrams else 0.0

    if keywords:
        k_ngrams = _char_ngrams(keywords)
        if k_ngrams:
            kw_score = len(q_ngrams & k_ngrams) / len(q_ngrams)
            score = max(score, kw_score * 1.2)

    return score
