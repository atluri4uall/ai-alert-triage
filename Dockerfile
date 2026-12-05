FROM python:3.12-slim AS base
WORKDIR /app
COPY pyproject.toml ./
COPY triage ./triage
RUN pip install --no-cache-dir .
USER 65534
EXPOSE 8080
CMD ["uvicorn", "triage.app:app", "--host", "0.0.0.0", "--port", "8080"]
