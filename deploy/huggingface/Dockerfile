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

COPY --chown=user requirements.txt ./
RUN pip install --user --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt

# Weights are part of the image, so a cold start does not download them.
COPY --chown=user fetch_model.py ./
RUN python fetch_model.py

COPY --chown=user backend ./backend
COPY --chown=user start.sh ./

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

EXPOSE 7860
CMD ["sh", "start.sh"]
