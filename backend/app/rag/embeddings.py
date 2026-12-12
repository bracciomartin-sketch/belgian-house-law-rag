"""Local dense embeddings with the official BAAI/bge-m3 ONNX export.

Runs on CPU with onnxruntime (no PyTorch, no GPU, no API key). The model
(about 2.3 GB) is downloaded once from Hugging Face into EMBEDDING_MODEL_DIR.
BGE-M3 maps French, Dutch and English into one vector space, so an English
question can match a Dutch article directly.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config import get_settings

logger = logging.getLogger(__name__)
HF_REPO = "BAAI/bge-m3"
FILES = ["onnx/model.onnx", "onnx/model.onnx_data", "onnx/tokenizer.json"]


def ensure_model(model_dir: Path) -> Path:
    """Download the ONNX export once. Returns the folder holding model.onnx."""
    onnx_dir = model_dir / "onnx"
    if all((model_dir / f).exists() for f in FILES):
        return onnx_dir
    from huggingface_hub import snapshot_download

    logger.info("downloading %s ONNX files to %s (one time, ~2.3 GB)", HF_REPO, model_dir)
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # plain HTTPS download, fewer hosts involved
    snapshot_download(HF_REPO, allow_patterns=["onnx/*"], local_dir=str(model_dir))
    return onnx_dir


class Embedder:
    def __init__(self, model_dir: Path, max_tokens: int = 1024, threads: int | None = None):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        onnx_dir = ensure_model(model_dir)
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(onnx_dir / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(onnx_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_tokens)
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        self.dimension = 1024

    def embed(self, texts: list[str], batch_size: int = 8) -> np.ndarray:
        """L2-normalised sentence embeddings, shape (len(texts), 1024)."""
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))  # similar lengths -> less padding
        out = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for start in range(0, len(order), batch_size):
            idx = order[start : start + batch_size]
            enc = self.tokenizer.encode_batch([texts[i] for i in idx])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            _, sentence = self.session.run(None, {"input_ids": ids, "attention_mask": mask})
            out[idx] = sentence / np.linalg.norm(sentence, axis=1, keepdims=True)
        return out


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    return Embedder(Path(s.embedding_model_dir), max_tokens=s.embedding_max_tokens)
