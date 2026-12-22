FROM python:3.10-slim

WORKDIR /app

COPY requirements.txt pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --no-deps .

EXPOSE 8000

# Mount the two parquet files and set JOINED_DATASET and SCORED_VUS to those paths.
# Pass ANTHROPIC_API_KEY (or OPENAI_API_KEY with an openai: MODEL) in the environment or with --env-file.
CMD ["python", "-m", "uvicorn", "genomic_evidence_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
