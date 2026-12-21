"""Local text embeddings (sentence-transformers), cached in SQLite. Falls back to TF-IDF if the model can't load."""
from __future__ import annotations

import io
import logging
import re

import numpy as np

log = logging.getLogger(__name__)
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


class Embedder:
    def __init__(self) -> None:
        self.name = MODEL_NAME
        self._model = None
        self._tfidf = None
        try:
            import torch
            from sentence_transformers import SentenceTransformer

            # A host's container sees all the machine's cores but may only use a few; too many threads crawl.
            torch.set_num_threads(min(4, torch.get_num_threads()))
            self._model = SentenceTransformer(MODEL_NAME)
        except Exception as e:  # offline first run, etc.
            log.warning("sentence-transformers unavailable (%s); using TF-IDF instead", e)
            self.name = "tfidf"

    def fit_fallback(self, corpus: list[str]) -> None:
        if self._model is None:
            from sklearn.feature_extraction.text import TfidfVectorizer

            self._tfidf = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=1, sublinear_tf=True)
            self._tfidf.fit(corpus)

    def encode(self, texts: list[str]) -> np.ndarray:
        if self._model is not None:
            return self._model.encode(texts, normalize_embeddings=True, batch_size=64, show_progress_bar=False).astype(np.float32)
        m = self._tfidf.transform(texts).toarray().astype(np.float32)
        n = np.linalg.norm(m, axis=1, keepdims=True)
        return m / np.where(n == 0, 1, n)


_BOILERPLATE = re.compile(
    r"equal opportunity|eeo|accommodation|disabilit|veteran|race, color|privacy (policy|notice)|benefits include|"
    r"pay range|salary range|compensation|we are an equal",
    re.I,
)


def job_chunks(title: str, company: str, description: str, words: int = 110, max_chunks: int = 8) -> list[str]:
    """Title plus ~110-word windows of the description, skipping legal boilerplate paragraphs."""
    chunks = [f"{title} at {company}"]
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n", description or "") if p.strip()]
    paras = [p for p in paras if not _BOILERPLATE.search(p)]
    words_list = " ".join(paras).split()
    for i in range(0, len(words_list), words):
        if len(chunks) > max_chunks:
            break
        piece = " ".join(words_list[i : i + words])
        if len(piece.split()) >= 8:
            chunks.append(f"{title}: {piece}")
    return chunks


def to_blob(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    np.save(buf, arr, allow_pickle=False)
    return buf.getvalue()


def from_blob(blob: bytes) -> np.ndarray:
    return np.load(io.BytesIO(blob), allow_pickle=False)
