# All-in-one image: the app, both engines, a headless Chromium.
# Build: docker build -t vtma .
# Run:   docker run --rm -p 8765:8765 -v "$PWD/data:/app/data" -e OPENROUTER_API_KEY vtma
# (Subscription CLIs such as Codex need their login inside the container; API keys or a local
#  Ollama at http://host.docker.internal:11434/v1 are simpler with Docker.)
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg libcairo2-dev libpango1.0-dev pkg-config build-essential fonts-dejavu \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md ./
COPY vtma ./vtma
RUN pip install --no-cache-dir -e ".[all]" && python -m playwright install --with-deps chromium
ENV VTMA_HOME=/app/data
EXPOSE 8765
CMD ["vtma", "serve", "--host", "0.0.0.0", "--port", "8765", "--no-browser", "--allow-host", "localhost"]
