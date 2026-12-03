FROM python:3.11-slim

# Install uv
RUN pip install --no-cache-dir uv

WORKDIR /app

# Copy dependency manifests first for layer caching
COPY pyproject.toml ./

# Install runtime deps only (no dev extras)
RUN uv pip install --system --no-cache \
    fastapi \
    "uvicorn[standard]" \
    pydantic-settings \
    chromadb \
    ibm-watsonx-ai \
    sentence-transformers

RUN useradd -m -u 1000 user

COPY --chown=user src/ ./src/
COPY --chown=user static/ ./static/
COPY --chown=user data/ ./data/

RUN mkdir -p /tmp/hf-cache /tmp/matplotlib \
    && chown -R user:user /app /tmp/hf-cache /tmp/matplotlib

USER user
ENV HF_HOME=/tmp/hf-cache
ENV MPLCONFIGDIR=/tmp/matplotlib
ENV HOME=/tmp

EXPOSE 7860

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:7860/health')"

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "7860"]
