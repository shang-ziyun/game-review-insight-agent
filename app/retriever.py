"""BM25 检索：零依赖实现，先跑通关键词召回，再谈向量召回。

为什么先 BM25：游戏攻略里大量专有名词（BOSS 名、装备名、词条名），
精确词命中往往比稠密向量更稳；且不需要 embedding 接口，离线可评测。
简历/README 里可以写"BM25 与向量召回两路对比"，这条就是对比的基线。
"""
import math
import re

CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
ASCII_WORD = re.compile(r"[a-zA-Z0-9_]+")


def tokenize(text: str) -> list[str]:
    """中文按字 bigram，英文数字按词。不需要分词器，避免 jieba 依赖。"""
    text = text.lower()
    tokens = [m.group() for m in ASCII_WORD.finditer(text)]
    for run in CJK_RUN.findall(text):
        if len(run) == 1:
            tokens.append(run)
        for i in range(len(run) - 1):
            tokens.append(run[i : i + 2])
    return tokens


class BM25Index:
    def __init__(self, docs: list[dict], k1: float = 1.5, b: float = 0.75):
        # docs: [{"id","title","source","text"}]
        self.docs = docs
        self.k1, self.b = k1, b
        self.doc_tokens = [tokenize(d["title"] + "\n" + d["text"]) for d in docs]
        self.doc_len = [len(t) for t in self.doc_tokens]
        self.avg_len = (sum(self.doc_len) / len(self.doc_len)) if self.docs else 0.0
        self.df: dict[str, int] = {}
        for tokens in self.doc_tokens:
            for term in set(tokens):
                self.df[term] = self.df.get(term, 0) + 1
        self.tf = []
        for tokens in self.doc_tokens:
            counter: dict[str, int] = {}
            for term in tokens:
                counter[term] = counter.get(term, 0) + 1
            self.tf.append(counter)
        self.n = len(self.docs)

    def _idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        q_terms = tokenize(query)
        scored = []
        for idx in range(self.n):
            score = 0.0
            for term in q_terms:
                f = self.tf[idx].get(term)
                if not f:
                    continue
                norm = f * (self.k1 + 1) / (
                    f + self.k1 * (1 - self.b + self.b * self.doc_len[idx] / (self.avg_len or 1))
                )
                score += self._idf(term) * norm
            if score > 0:
                scored.append((score, idx))
        scored.sort(reverse=True)
        out = []
        for score, idx in scored[:top_k]:
            doc = dict(self.docs[idx])
            doc["score"] = round(score, 3)
            out.append(doc)
        return out
