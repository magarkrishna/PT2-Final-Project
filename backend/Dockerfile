FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/* 
#delete apt's package index after install to shrink the layer

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt 
# installs Python dependencies.

COPY . .
RUN chmod +x entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["./entrypoint.sh"]
#Reproducibility , Isolation, Runs migrations + gunicorn consistently, clean image