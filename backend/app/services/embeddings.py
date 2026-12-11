"""CPU embeddings. Model files must be prepared before serving requests."""

import math
from threading import Lock

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
# MODEL_ID identifies this pinned snapshot, pooling implementation and query prefix.
MODEL_REVISION = "46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59"
MODEL_ID = "bge-small-zh-v1.5/fastembed-0.9.1/query-prefix-v1"
DIMENSIONS = 512


class Embedder:
    def __init__(self, cache, *, local_only=True):
        self.cache = cache
        self.local_only = local_only
        self._model = None
        self._lock = Lock()

    def encode(self, texts, *, query=False):
        # One inference at a time in each process avoids unbounded CPU contention.
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                if not self.local_only:
                    from huggingface_hub import snapshot_download

                    snapshot_download(
                        repo_id="Qdrant/bge-small-zh-v1.5",
                        revision=MODEL_REVISION,
                        cache_dir=str(self.cache),
                        allow_patterns=[
                            "config.json",
                            "model_optimized.onnx",
                            "special_tokens_map.json",
                            "tokenizer_config.json",
                            "tokenizer.json",
                        ],
                    )
                snapshot = (
                    self.cache / "models--Qdrant--bge-small-zh-v1.5" / "snapshots" / MODEL_REVISION
                )
                if not (snapshot / "model_optimized.onnx").is_file():
                    raise FileNotFoundError("Prepare the pinned embedding model first")
                self._model = TextEmbedding(
                    MODEL_NAME,
                    cache_dir=str(self.cache),
                    threads=2,
                    local_files_only=self.local_only,
                    specific_model_path=str(snapshot),
                )
            if query:
                texts = ["为这个句子生成表示以用于检索相关文章：" + t for t in texts]
            vectors = [v.tolist() for v in self._model.embed(texts, batch_size=16)]
        if len(vectors) != len(texts) or any(
            len(v) != DIMENSIONS
            or not all(math.isfinite(n) for n in v)
            or sum(n * n for n in v) < 0.5
            for v in vectors
        ):
            raise ValueError("Invalid embedding output")
        return vectors
