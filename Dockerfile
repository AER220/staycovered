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

# Copy application source
COPY src/ ./src/
COPY static/ ./static/
COPY data/ ./data/

# Expose the port uvicorn will listen on
EXPOSE 7860

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:7860/health')"

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "7860"]
