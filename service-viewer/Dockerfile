FROM python:3.12-slim

WORKDIR /app

# Install curl for container healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . /app

ENV HOST=0.0.0.0
ENV PORT=8082
ENV DOCKER_ONLY=true
ENV PYTHONUNBUFFERED=1

EXPOSE 8082

HEALTHCHECK --interval=20s --timeout=3s --retries=3 \
    CMD curl -f http://localhost:8082/health || exit 1

CMD ["python3", "run.py"]
