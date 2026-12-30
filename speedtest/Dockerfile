FROM python:3.13-alpine
ARG ST_VER=1.2.0
RUN wget -qO- "https://install.speedtest.net/app/cli/ookla-speedtest-${ST_VER}-linux-$(uname -m).tgz" \
    | tar -xz -C /usr/local/bin speedtest
WORKDIR /app
ENV HOME=/data
CMD ["python3", "-B", "-u", "app.py"]
