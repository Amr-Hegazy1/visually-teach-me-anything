# Network-less sandbox for rendering AI-written Manim scenes.
# Build:  docker build -t vtma-manim-sandbox -f docker/manim-sandbox.Dockerfile .
# Use:    Settings > Rendering > "Run generated Manim code" > Docker
FROM manimcommunity/manim:stable
USER root
RUN pip install --no-cache-dir "numpy<3" "matplotlib>=3.7" && mkdir -p /work && chmod 777 /work
WORKDIR /work
USER manimuser
