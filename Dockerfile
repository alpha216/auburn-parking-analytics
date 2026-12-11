# Runtime for server/start.py. Code is NOT baked in: compose bind-mounts
# the repo at /app (see ~/parking-docker/compose.yaml).
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
COPY server/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /app
CMD ["python", "-u", "server/start.py"]
