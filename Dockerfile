FROM python:3.10-slim

WORKDIR /app

COPY requirements.txt pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --no-deps .

EXPOSE 8000

# Notes for running the image. Both are given at run time, never built in:
# - Mount the two parquet files (docker run -v) and set JOINED_DATASET and SCORED_VUS to those paths.
# - Pass the keys with --env-file .env: OPENAI_API_KEY for the default model, or ANTHROPIC_API_KEY
#   with MODEL=anthropic:.... A key written into the Dockerfile would be stored in the image.
CMD ["python", "-m", "uvicorn", "genomic_evidence_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
