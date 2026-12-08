FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LEAK_ANALYSIS_MODEL_PATH=/app/model/model.joblib

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install . && useradd --create-home app && mkdir -p /app/model \
    && leak-analysis-train --events 2000 --min-accuracy 0.9 && chown -R app /app/model

USER app
EXPOSE 8000
CMD ["leak-detector", "--host", "0.0.0.0", "--port", "8000"]
