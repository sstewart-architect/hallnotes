# The Hallnotes demo: the whole app on a few recordings, a fresh project for each visitor (hallnotes/demo.py).
#
#   docker build -f packaging/demo/Dockerfile -t hallnotes-demo .
#   docker run --rm -p 8080:8080 hallnotes-demo                      # the synthetic recording
#   docker run --rm -p 8080:8080 -e HALLNOTES_DEMO_URL="https://example.org/One.wav https://example.org/Two.wav" hallnotes-demo
#
# then open http://localhost:8080. Each release publishes it as ghcr.io/sstewart-architect/hallnotes-demo
# (.github/workflows/demo-image.yml). Settings, all optional:
#   HALLNOTES_DEMO_URL           the recordings to download when the container starts: WAV URLs separated by spaces,
#                                each listed under its file name, in this order; else a synthetic one
#   HALLNOTES_DEMO_FEEDBACK_URL  where the demo's Send feedback link goes; else a GitHub issue form
#   HALLNOTES_DEMO_KEEP_MINUTES  how long a visitor's work is kept after their last request, in minutes (the page
#                                says so); else 60. Set it to match a website that stops the container sooner
# The container keeps its visitors on its own disk: run one instance (or sticky sessions) behind a load balancer.
#
# Kept small: ffmpeg is the Mac app's (packaging/build_ffmpeg.sh, about 3 MB, LGPL, only what Hallnotes uses; its
# sources are in /usr/share/hallnotes/ffmpeg-sources), built in a stage of its own so no compiler reaches the image.
# Hallnotes goes in a virtual environment built in another, without the optional numba (the limiter is a second or
# two slower on a full export, for 200 MB less).

FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS ffmpeg
RUN apt-get update && apt-get install -y --no-install-recommends build-essential nasm curl ca-certificates xz-utils \
    && rm -rf /var/lib/apt/lists/*
COPY packaging/build_ffmpeg.sh /build_ffmpeg.sh
RUN bash /build_ffmpeg.sh /ffmpeg

FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS app
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY hallnotes ./hallnotes
RUN python -m venv /venv && /venv/bin/pip install --no-cache-dir . && /venv/bin/pip uninstall -y -q pip

FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
COPY --from=ffmpeg /ffmpeg/ffmpeg /usr/local/bin/ffmpeg
COPY --from=ffmpeg /ffmpeg/SOURCES.txt /ffmpeg/sources/ /usr/share/hallnotes/ffmpeg-sources/
COPY --from=app /venv /venv
RUN useradd --create-home --uid 10001 hallnotes && mkdir /data && chown hallnotes /data
USER hallnotes
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/matplotlib
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if b'\"ready\": true' in urllib.request.urlopen('http://127.0.0.1:8080/api/demo/status').read() else 1)"
CMD ["hallnotes", "serve", "--demo", "/data", "--host", "0.0.0.0", "--port", "8080", "--no-browser"]
