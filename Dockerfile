FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY . .
RUN mkdir -p /data/runs

ENV PORT=8000 \
    TRAWL_RUNS=/data/runs

EXPOSE 8000

CMD ["sh", "-c", "python -m trawl web --host 0.0.0.0 --port ${PORT} --no-browser"]
