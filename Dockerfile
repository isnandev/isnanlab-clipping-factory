# isnanlab-clipping-factory in a container (any host OS).
#   docker build -t clipping-factory .
#   docker run --rm -v "$PWD:/work" clipping-factory ingest "<url>" --out /work/clips
FROM node:22-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-pip ffmpeg curl ca-certificates fonts-dejavu-core fonts-noto-color-emoji \
      libnss3 libdbus-1-3 libatk1.0-0 libgbm-dev libasound2 libxrandr2 libxkbcommon-dev \
      libxfixes3 libxcomposite1 libxdamage1 libatk-bridge2.0-0 libpango-1.0-0 libcairo2 libcups2 \
    && rm -rf /var/lib/apt/lists/*

ENV CLIPPING_FACTORY_HOME=/opt/cf PATH="/root/.local/bin:${PATH}" PYTHONUNBUFFERED=1
COPY . /opt/skill
RUN python3 /opt/skill/scripts/cf.py setup

WORKDIR /work
ENTRYPOINT ["python3", "/opt/skill/scripts/cf.py"]
CMD ["doctor"]
