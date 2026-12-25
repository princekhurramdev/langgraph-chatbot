"""A LangChain tool that searches the user's uploaded documents.

Search is hybrid: FAISS finds passages with similar meaning, BM25 finds passages that
contain the query's exact words (names, codes, numbers). The two rankings are merged
with reciprocal rank fusion, so a passage that ranks well in either list makes the cut.
"""

import math
import re
from collections import Counter

from langchain_core.tools import tool

from src.langgraphagenticai.identity import IDENTITY_PROMPT

DOCS_SYSTEM_PROMPT = IDENTITY_PROMPT + (
    "You answer questions about the user's uploaded documents. "
    "Call the search_documents tool before answering any question about the documents. "
    "Base your answer only on the passages it returns and cite them inline using the "
    "bracketed tags exactly as given, for example [report.pdf p.3]. "
    "If the passages do not contain the answer, say that the documents don't cover it."
)

RRF_K = 60  # standard reciprocal-rank-fusion constant; dampens the weight of top ranks
CANDIDATES_PER_SEARCH = 3  # each search returns k * this many candidates before fusion
TOKEN = re.compile(r"\w+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in TOKEN.findall(text)]


class BM25:
    """A small Okapi BM25 keyword index over a list of texts."""

    def __init__(self, texts, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.term_counts = [Counter(tokenize(text)) for text in texts]
        self.lengths = [sum(counts.values()) for counts in self.term_counts]
        self.average_length = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        document_frequency = Counter()
        for counts in self.term_counts:
            document_frequency.update(counts.keys())
        total = len(self.term_counts)
        self.idf = {
            term: math.log(1 + (total - count + 0.5) / (count + 0.5)) for term, count in document_frequency.items()
        }

    def top(self, query: str, k: int) -> list[int]:
        """Indexes of the k best-matching texts (only texts sharing a word with the query)."""
        terms = set(tokenize(query))
        scored = []
        for index, counts in enumerate(self.term_counts):
            score = 0.0
            length_norm = 1 - self.b + self.b * self.lengths[index] / (self.average_length or 1)
            for term in terms:
                frequency = counts.get(term)
                if frequency:
                    score += self.idf[term] * frequency * (self.k1 + 1) / (frequency + self.k1 * length_norm)
            if score > 0:
                scored.append((score, index))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [index for _, index in scored[:k]]


def stored_documents(vector_store) -> list:
    """Every chunk held by the store (empty if the store type doesn't expose them)."""
    data = getattr(vector_store, "documents", None)
    return list(data.values()) if isinstance(data, dict) else []


def _key(document):
    return (document.metadata.get("source"), document.metadata.get("page"), document.page_content)


def reciprocal_rank_fusion(rankings, k):
    """Merge several ranked lists of documents; documents found by more lists rank higher."""
    scores, documents = {}, {}
    for ranking in rankings:
        for rank, document in enumerate(ranking):
            key = _key(document)
            documents.setdefault(key, document)
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    best = sorted(scores, key=scores.get, reverse=True)[:k]
    return [documents[key] for key in best]


def format_citation(metadata: dict) -> str:
    source = metadata.get("source", "document")
    page = metadata.get("page")
    return f"[{source} p.{page}]" if page else f"[{source}]"


def hybrid_search(vector_store, query: str, k: int = 4, keyword_index=None, chunks=None):
    """Top k passages for the query, fusing meaning-based and keyword rankings."""
    candidates = k * CANDIDATES_PER_SEARCH
    semantic = vector_store.similarity_search(query, k=candidates)
    if not keyword_index or not chunks:
        return semantic[:k]
    keyword = [chunks[index] for index in keyword_index.top(query, candidates)]
    return reciprocal_rank_fusion([semantic, keyword], k)


def create_retriever_tool(vector_store, k=4):
    # The keyword index is built once per tool; a new upload builds a new graph and tool.
    chunks = stored_documents(vector_store)
    keyword_index = BM25([chunk.page_content for chunk in chunks]) if chunks else None

    @tool("search_documents")
    def search_documents(query: str) -> str:
        """Search the user's uploaded documents and return the most relevant passages with citation tags."""
        documents = hybrid_search(vector_store, query, k, keyword_index, chunks)
        if not documents:
            return "No relevant passages were found in the uploaded documents."
        return "\n\n---\n\n".join(
            f"{format_citation(doc.metadata)}\n{doc.page_content}" for doc in documents
        )

    return search_documents
