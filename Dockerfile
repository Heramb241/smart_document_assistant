# Runs the app in a container. Based on Streamlit's Docker guide:
# https://docs.streamlit.io/deploy/tutorials/docker
# Use it through compose.yaml, which publishes the port on this computer only.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/app/data

WORKDIR /app

# Installed first so a code change doesn't reinstall every package.
COPY requirements.txt .
RUN pip install -r requirements.txt

# The app doesn't run as root. data/ is where the volume is mounted.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data \
    && chown app:app /app/data
COPY --chown=app:app . .
USER app

EXPOSE 8501

# The slim image has no curl, so Python does the health check.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4)"]

# 0.0.0.0 is needed inside a container, or Docker can't forward the port to it.
# compose.yaml then publishes the port on 127.0.0.1 only.
ENTRYPOINT ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
