# Geter Studio: the web app, and the same image can run the full film CLI.
#   build:  docker build -t geter-studio .
#   web:    docker run --rm -p 8000:8000 geter-studio        -> http://localhost:8000
#   film:   docker run --rm --env-file .env -v "${PWD}/outputs:/app/outputs" geter-studio python -m pipeline film

# 1. Start from a small official Python image (same version the tests were pinned on)
FROM python:3.13-slim

# 2. ffmpeg renders and assembles the full film (the studio itself does not need it)
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

# 3. Python settings: print logs straight away, do not write .pyc files
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STUDIO_CACHE=/tmp/geter-studio

WORKDIR /app

# 4. Install packages first: Docker caches this layer, so code edits rebuild in seconds
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 5. Copy the project (.dockerignore keeps out .env, .venv, outputs and other junk)
COPY . .

# 6. Run as a normal user, not root: safer if anything ever goes wrong
RUN useradd --create-home studio && chown -R studio /app
USER studio

# 7. Hosting sites (Render) choose the port through $PORT; 8000 when run locally.
#    0.0.0.0 = accept connections from outside the container.
#    The visitor's IP is read by studio/main.py:client_ip from Cloudflare's
#    CF-Connecting-IP, not X-Forwarded-For (the visitor can write that, F-27).
#    --workers 1: uvicorn otherwise starts $WEB_CONCURRENCY processes, each with its own
#    rate-limit counter (F-27), and every extra process costs RAM on a 512 MB plan.
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health')"
CMD ["sh", "-c", "uvicorn studio.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
