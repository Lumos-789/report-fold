FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY pyproject.toml README.md LICENSE ./
COPY report_fold ./report_fold
RUN pip install --no-cache-dir --no-deps . \
    && useradd --create-home --uid 10001 fold \
    && mkdir /data && chown fold:fold /data
USER fold
ENV PYTHONUNBUFFERED=1

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"]
CMD ["report-fold", "serve", "--host", "0.0.0.0", "--port", "8000", "--data", "/data"]
