"""Read-only model loading must not require a writable terminal progress stream."""
import contextlib
import io
from pathlib import Path

import pytest


@pytest.mark.parametrize("role", ["embedding", "reranker"])
def test_local_model_loads_with_unwritable_stderr(role):
    root = Path(__file__).resolve().parents[1]
    if not (root / "data/models/ready.json").is_file():
        pytest.skip("local semantic models not prepared")
    from huggingface_hub.utils import enable_progress_bars
    from transformers.utils import logging as model_logging

    from macaugov_rag.local_models import MODELS, local_model_paths
    from macaugov_rag.reranking import _cross_encoder
    from macaugov_rag.vector import _sentence_model

    class UnwritableStderr(io.TextIOBase):
        def write(self, text):
            raise OSError(22, "synthetic invalid progress stream")

    paths = local_model_paths(root)
    enable_progress_bars()
    model_logging.enable_progress_bar()
    if role == "embedding":
        _sentence_model.cache_clear()
    else:
        _cross_encoder.cache_clear()
    with contextlib.redirect_stderr(UnwritableStderr()):
        if role == "embedding":
            model = _sentence_model(str(paths[role]), True, MODELS[role][1])
            vector = model.encode(["固定驗收文字"], normalize_embeddings=True, show_progress_bar=False)
            assert vector.shape[0] == 1
        else:
            model = _cross_encoder(str(paths[role]), True)
            scores = model.predict([("固定問題", "固定證據文字")], show_progress_bar=False)
            assert len(scores) == 1
