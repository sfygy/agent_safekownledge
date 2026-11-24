"""Encode leaf text with the local bge-m3 checkpoint.

The vector is the normalized CLS embedding of ``text``. Callers store that
vector in Milvus and keep the sentence itself in KingbaseES.
"""

from __future__ import annotations

from pathlib import Path

import torch
import torch.nn.functional as functional
from transformers import AutoModel, AutoTokenizer


def resolve_bge_snapshot(model_path: Path) -> Path:
    """Accept either a model directory or the Hugging Face cache root."""

    if (model_path / "config.json").is_file():
        return model_path
    snapshots = model_path / "snapshots"
    if snapshots.is_dir():
        candidates = [path for path in snapshots.iterdir() if (path / "config.json").is_file()]
        if candidates:
            return sorted(candidates)[-1]
    raise FileNotFoundError(f"bge-m3 snapshot not found under {model_path}")


class BgeTextEmbedder:
    def __init__(self, model_path: Path) -> None:
        snapshot = resolve_bge_snapshot(model_path)
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(snapshot)
        self.model = AutoModel.from_pretrained(snapshot)
        self.model.to(self.device)
        self.model.eval()

    def encode(self, texts: list[str], batch_size: int = 8) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            encoded = self.tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            ).to(self.device)
            with torch.no_grad():
                hidden = self.model(**encoded).last_hidden_state[:, 0]
                normalized = functional.normalize(hidden, p=2, dim=1)
            vectors.extend(normalized.cpu().tolist())
        return vectors
