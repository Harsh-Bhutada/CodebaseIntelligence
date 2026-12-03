"""Local CPU embedding adapter implementing the frozen Embedder protocol."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.contracts.models import EmbeddingConfigMetadata
from app.core.errors import InvalidInputError


def _default_sentence_transformer_loader(
    model_name: str,
    *,
    revision: str | None,
    device: str,
) -> Any:
    from sentence_transformers import SentenceTransformer

    kwargs: dict[str, Any] = {"device": device}
    if revision:
        kwargs["revision"] = revision
    return SentenceTransformer(model_name, **kwargs)


class LocalSentenceTransformerEmbedder:
    """CPU-targeted local embedder validating model dimension and input token bounds."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-en-v1.5",
        *,
        expected_dimension: int = 384,
        model_revision: str = "",
        normalize: bool = True,
        device: str = "cpu",
        max_input_tokens: int = 512,
        model_loader: Callable[..., Any] | None = None,
    ) -> None:
        if not model_name.strip():
            raise InvalidInputError("embedding_model must be non-empty.")
        if expected_dimension < 1:
            raise InvalidInputError("embedding_dimension must be >= 1.")

        self._model_name = model_name.strip()
        self._model_revision = model_revision.strip()
        self._expected_dimension = expected_dimension
        self._normalize = normalize
        self._device = device
        self._max_input_tokens = max_input_tokens

        loader = model_loader or _default_sentence_transformer_loader
        self._model = loader(
            self._model_name,
            revision=self._model_revision or None,
            device=self._device,
        )

        actual_dim = self._model.get_sentence_embedding_dimension()
        if actual_dim is None or int(actual_dim) != self._expected_dimension:
            raise InvalidInputError(
                "Configured embedding dimension does not match loaded model dimension.",
                details={
                    "model": self._model_name,
                    "expected_dimension": self._expected_dimension,
                    "actual_dimension": actual_dim,
                },
            )
        self._dimension = int(actual_dim)

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def model_revision(self) -> str:
        return self._model_revision

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def normalize(self) -> bool:
        return self._normalize

    @property
    def max_input_tokens(self) -> int:
        """Return effective per-chunk token ceiling enforced before embedding."""
        max_seq = getattr(self._model, "max_seq_length", None)
        if max_seq is not None:
            return min(int(max_seq), self._max_input_tokens)
        return self._max_input_tokens

    def count_tokens(self, text: str) -> int | None:
        """Return tokenizer length including special tokens when tokenizer is available."""
        tokenizer = getattr(self._model, "tokenizer", None)
        if tokenizer is None:
            return None
        return len(tokenizer.encode(text, add_special_tokens=True, truncation=False))

    def metadata(self) -> EmbeddingConfigMetadata:
        """Return frozen embedding configuration metadata for snapshot tracking."""
        return EmbeddingConfigMetadata(
            model=self._model_name,
            revision=self._model_revision,
            dimension=self._dimension,
            normalize=self._normalize,
        )

    def _validate_token_lengths(self, texts: list[str]) -> None:
        effective_limit = self.max_input_tokens
        for idx, text in enumerate(texts):
            token_count = self.count_tokens(text)
            if token_count is not None and token_count > effective_limit:
                raise InvalidInputError(
                    "Input text exceeds embedding model token limit; split into smaller chunks.",
                    details={
                        "index": idx,
                        "token_count": token_count,
                        "max_tokens": effective_limit,
                    },
                )

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Encode non-empty texts consistently using configured normalization."""
        if not texts:
            return []
        self._validate_token_lengths(texts)
        encoded = self._model.encode(
            texts,
            normalize_embeddings=self._normalize,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [[float(val) for val in row] for row in encoded]
