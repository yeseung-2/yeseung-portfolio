# Build context: repository root (see railway.json and .dockerignore).
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 user
WORKDIR /home/user/app
RUN chown user:user /home/user/app
USER user

ENV PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TOKENIZERS_PARALLELISM=false

# Runtime packages only, with the CPU build of torch.
COPY --chown=user backend/requirements-lock.txt ./
RUN grep -vE '^(pytest|iniconfig|pluggy)==' requirements-lock.txt \
      | sed 's/^torch==\(.*\)$/torch==\1+cpu/' > requirements.txt \
 && pip install --user --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt

# Weights are part of the image, so a cold start does not download them.
COPY --chown=user deploy/railway/fetch_model.py ./
RUN python fetch_model.py

COPY --chown=user backend/app ./backend/app
COPY --chown=user backend/config/ingestion_policy.json ./backend/config/
COPY --chown=user deploy/railway/start.sh deploy/railway/check_neo4j.py ./

ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    EMBEDDING_PRELOAD=true \
    KNOWLEDGE_RUNTIME=operational \
    KNOWLEDGE_SOURCE_BACKEND=neo4j \
    KNOWLEDGE_CONTENT_BACKEND=published \
    KNOWLEDGE_POLICY_PATH=/home/user/app/runtime/publication_policy.json \
    LOCAL_ADMIN_ENABLED=0 \
    ADMIN_COOKIE_SECURE=true \
    ADMIN_COOKIE_SAMESITE=lax

CMD ["sh", "start.sh"]
