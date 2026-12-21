FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FINDER_DATA_DIR=/data \
    FINDER_HOSTED=1 \
    HF_HOME=/opt/hf-cache

WORKDIR /app

# CPU-only PyTorch keeps the image and memory use much smaller than the default build
COPY requirements.txt .
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r requirements.txt

# Download the resume-matching model at build time so the site starts quickly
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

COPY . .
RUN mkdir -p /data

EXPOSE 8501
CMD ["sh", "scripts/start.sh"]
