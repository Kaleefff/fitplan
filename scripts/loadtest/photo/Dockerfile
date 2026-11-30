# T-04 photo probe (scripts/loadtest/photo_probe.py): Python with tc (iproute2) for netem.
# Built and run through scripts/loadtest/docker-compose.loadtest.yml (service photo-probe).
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends iproute2 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir requests==2.32.5 pillow==11.3.0

# runs as root: tc needs NET_ADMIN inside the container's own network namespace only
WORKDIR /mnt/loadtest
ENTRYPOINT ["python", "/mnt/loadtest/photo_probe.py"]
