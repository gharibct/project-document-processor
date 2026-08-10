"""Local embedding model wrapper (sentence-transformers), loaded once per process.

Defaults to BAAI/bge-small-en-v1.5, a small (~130MB), CPU-friendly model
with a 512-token window. Configurable via EMBEDDING_MODEL so another
Sentence-Transformers-compatible model can be swapped in - the rest of the
application only depends on this class's interface, never on a specific
model.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_BATCH_SIZE = 32

# BGE models are trained for asymmetric search: queries get this instruction
# prefix, passages/documents do not. Harmless no-op for models that don't
# expect a prefix.
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class EmbeddingService:
    """Wraps a local sentence-transformers model. Loads the model once, lazily, on first use."""

    def __init__(
        self,
        model_name: Optional[str] = None,
        device: Optional[str] = None,
        batch_size: Optional[int] = None,
    ) -> None:
        self.model_name = model_name or os.getenv("EMBEDDING_MODEL", DEFAULT_MODEL)
        self.device = device or os.getenv("EMBEDDING_DEVICE", "cpu")
        self.batch_size = batch_size or int(os.getenv("EMBEDDING_BATCH_SIZE", str(DEFAULT_BATCH_SIZE)))
        self._model = None

    def _get_model(self):
        if self._model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            if self.device == "cpu":
                # torch defaults to half the logical cores; encoding is the
                # single biggest fixed cost in the RAG pipeline, so use them all.
                cpu_count = os.cpu_count() or 1
                torch.set_num_threads(cpu_count)

            logger.info(
                "Loading embedding model '%s' on %s (cached for the rest of this run)",
                self.model_name,
                self.device,
            )
            self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        model = self._get_model()
        if not texts:
            return np.zeros((0, model.get_sentence_embedding_dimension()), dtype=np.float32)
        embeddings = model.encode(
            texts,
            batch_size=self.batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return embeddings.astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        model = self._get_model()
        prefixed = f"{BGE_QUERY_INSTRUCTION}{text}"
        embedding = model.encode(
            [prefixed],
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return embedding[0].astype(np.float32)
