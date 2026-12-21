FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && pip install --no-cache-dir -r requirements.txt \
 && pip install --no-cache-dir \
      "musegadget @ git+https://github.com/meta/muse-gadget-sdk@main#subdirectory=linux" \
 && apt-get purge -y git \
 && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*
COPY monitor.py .
COPY gadget/monitor_gadget.py .
COPY gadget/entrypoint.sh .
# Strip CR in case the checkout came from Windows with CRLF line endings.
RUN sed -i 's/\r$//' entrypoint.sh && chmod +x entrypoint.sh

# Paired state (from SETUP-WSL.md) is mounted at /var/lib/musegadget.
# No Bluetooth in the container: pairing happens outside, state is a file.
ENV MUSEGADGET=/usr/local/bin/musegadget

ENTRYPOINT ["./entrypoint.sh"]
