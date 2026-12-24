FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/cache/huggingface

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 curl \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.16.0+cpu 
#the container runs on CPU, much smaller

COPY requirements.txt .
RUN pip install -r requirements.txt

#Model baking
RUN mkdir -p /app/cache/huggingface \
    && python -c "from faster_whisper import WhisperModel; from transformers import AutoFeatureExtractor, AutoModel; WhisperModel('tiny.en', device='cpu', compute_type='int8'); AutoFeatureExtractor.from_pretrained('facebook/wav2vec2-base', cache_dir='/app/cache/huggingface'); AutoModel.from_pretrained('facebook/wav2vec2-base', cache_dir='/app/cache/huggingface')"

COPY . /app

EXPOSE 5000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "5000", "--workers", "1"]
