"""Download the pinned BGE-M3 revision into the cache layout the app reads."""

from pathlib import Path

from huggingface_hub import snapshot_download

REPO = "BAAI/bge-m3"
# Same commit as app.knowledge.operational_embedding.EXPECTED_REVISION.
REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
CACHE = Path(__file__).resolve().parent / ".cache" / "sentence-transformers"

snapshot_download(
    REPO,
    revision=REVISION,
    cache_dir=CACHE,
    allow_patterns=["*.json", "sentencepiece.bpe.model", "pytorch_model.bin", "1_Pooling/*"],
    ignore_patterns=["onnx/*"],
)
# A download by commit writes no ref. The app finds the snapshot through it.
ref = CACHE / "models--BAAI--bge-m3" / "refs" / "main"
ref.parent.mkdir(parents=True, exist_ok=True)
ref.write_text(REVISION, encoding="utf-8")
