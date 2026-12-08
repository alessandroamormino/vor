# Model registry

Every model weight vor downloads must be registered here before any code loads it. Weights are
fetched at build time or first run by pinned revision, verified against the sha256 below, and are
never committed to this repository. Model licences follow the same deny list as software
dependencies (`licenses.toml`): no AGPL/GPL/LGPL, SSPL, BUSL, Elastic, CC-BY-NC or other
non-commercial terms. `tests/repo/test_models_registry.py` fails CI on a row with a denied licence
or a malformed revision or hash, on a committed weight file, and on a model loader outside
`src/vor/models/`.

To add a model: add a row (SPDX licence, full 40-character commit revision, sha256 of the weights
file you download), then write the loader under `src/vor/models/`.

| id | purpose | licence | revision | weights sha256 | source | status |
|----|---------|---------|----------|----------------|--------|--------|
| `intfloat/multilingual-e5-small` | Lite default dense embeddings (Phase 4) | `MIT` | `614241f622f53c4eeff9890bdc4f31cfecc418b3` | `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665` (file `onnx/model.onnx`) | `https://huggingface.co/intfloat/multilingual-e5-small` | `planned` |

## Never use

These look convenient (some are built into popular libraries) but their licences are not
permissive enough for a resellable product.

- jina-embeddings v3, v4 and v5, jina-clip-v2: CC-BY-NC-4.0 (non-commercial)
- jina-reranker-v2-base-multilingual: CC-BY-NC-4.0
- EmbeddingGemma: Gemma terms of use (not OSI, use restrictions)
- spaCy `it_core_news_*`: CC BY-NC-SA 3.0
- `nvidia/gliner-PII`: NVIDIA terms (Hugging Face licence `other`)
- WikiNEuRal (`Babelscape/wikineural-multilingual-ner`): CC-BY-NC-SA-4.0
