# DocuMind backend runtime image.
#
# Build context: ./backend  (see compose.yaml and backend/.dockerignore).
# The image contains no secrets:
#   * configuration is supplied at runtime via environment variables (compose);
#   * the locally-provisioned models (whisper, media-verification)
#     are mounted read-only at /app/models by compose — they are gitignored
#     operator assets and must never be baked into a layer.
# Pinned MiniLM embedding and reranker models are provisioned at build time.
# Optional CLIP assets are included only if present in the build context.
#
# Build arg PRELOAD_EMBEDDING_MODEL=0 skips that download for a network-free
# build (the exact pinned embedding model must then be provisioned separately).

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HUB_DISABLE_TELEMETRY=1

# libgomp1 provides the OpenMP runtime used by the torch / onnxruntime wheels.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ---- Dependencies -----------------------------------------------------------
# gTTS is installed with --no-deps on purpose: its published metadata declares
# click<8.2, which conflicts with huggingface_hub's click>=8.4.2, so a normal
# resolve fails. Its Python runtime API does not use click. This mirrors the
# documented provisioning step in requirements.txt.
# This image uses CPU inference. Install the same pinned torch/torchvision
# versions from PyTorch's CPU index first, preventing PyPI's Linux CUDA wheels
# from adding several gigabytes to a deployment that does not configure a GPU.
COPY requirements.txt ./
RUN python -m pip install --upgrade pip \
    && python -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.13.0+cpu' 'torchvision==0.28.0+cpu' \
    && grep -v '^gTTS' requirements.txt > /tmp/requirements-docker.txt \
    && python -m pip install -r /tmp/requirements-docker.txt \
    && python -m pip install --no-deps gTTS==2.5.4 \
    && rm -f /tmp/requirements-docker.txt

# ---- Application code -------------------------------------------------------
COPY --chown=10001:10001 . .

# ---- Pinned embedding model (verified against the production vector space) ---
ARG PRELOAD_EMBEDDING_MODEL=1
RUN if [ "$PRELOAD_EMBEDDING_MODEL" = "1" ]; then \
        python -m embeddings.provision_model \
        && python -m embeddings.provision_reranker; \
    else \
        echo "PRELOAD_EMBEDDING_MODEL=0: skipping embedding and reranker preload"; \
    fi

# ---- Non-root runtime user --------------------------------------------------
# /app/uploads is created here so the named volume inherits its ownership on
# first use; otherwise the non-root user could not write to the upload volume.
RUN mkdir -p /app/uploads \
    && useradd --create-home --uid 10001 appuser \
    && chown appuser:appuser /app/uploads \
    && chmod 0755 /app/docker-entrypoint.sh

USER appuser

EXPOSE 8000

# Entrypoint validates the provisioned models, applies Alembic migrations, then
# starts uvicorn with a single worker (model singletons are per-process).
ENTRYPOINT ["/app/docker-entrypoint.sh"]
