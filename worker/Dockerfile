# syntax=docker/dockerfile:1

FROM rust:1-bookworm AS rust-builder
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY src ./src
COPY tests ./tests
COPY languages.toml ./
RUN cargo build --release --locked

FROM ubuntu:24.04 AS isolate-builder
ARG ISOLATE_VERSION=v2.1
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        git \
        libcap-dev \
        libsystemd-dev \
        pkg-config \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch "${ISOLATE_VERSION}" https://github.com/ioi/isolate.git /tmp/isolate \
    && make -C /tmp/isolate isolate \
    && make -C /tmp/isolate install

FROM ubuntu:24.04 AS runtime
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        gcc \
        g++ \
        gnupg \
        golang-go \
        openjdk-21-jdk-headless \
        libcap2 \
        libsystemd0 \
        python3.12 \
        python3-minimal \
        rustc \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && ln -sf /usr/bin/python3.12 /usr/bin/python3 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /opt/reejudge/gocache \
    && GOCACHE=/opt/reejudge/gocache GOPATH=/tmp/gopath HOME=/tmp go build std \
    && chmod -R a+rX,a-w /opt/reejudge/gocache \
    && chmod 644 /opt/reejudge/gocache/trim.txt \
    && rm -rf /tmp/gopath

COPY --from=isolate-builder /usr/local/bin/isolate /usr/local/bin/isolate
COPY --from=isolate-builder /usr/local/etc/isolate /usr/local/etc/isolate
RUN chmod 4755 /usr/local/bin/isolate

COPY --from=rust-builder /build/target/release/reejudge-worker /usr/local/bin/reejudge-worker

WORKDIR /opt/reejudge
COPY languages.toml /opt/reejudge/languages.toml
COPY scripts/build-pch.sh /opt/reejudge/build-pch.sh
RUN JAVA_HOME_DIR="$(dirname "$(dirname "$(readlink -f /usr/bin/javac)")")" \
    && ln -sf "$JAVA_HOME_DIR/bin/javac" /usr/bin/javac \
    && ln -sf "$JAVA_HOME_DIR/bin/java" /usr/bin/java \
    && ln -sf "$(readlink -f /usr/bin/cc)" /usr/bin/cc \
    && find "$JAVA_HOME_DIR" -type l | while IFS= read -r link; do \
        target="$(readlink -f "$link" || true)"; \
        case "$target" in /etc/*) if [ -f "$target" ]; then rm -f "$link" && cp "$target" "$link"; fi ;; esac; \
    done \
    && chmod +x /opt/reejudge/build-pch.sh \
    && /opt/reejudge/build-pch.sh /opt/reejudge/languages.toml /opt/reejudge/pch \
    && mkdir -p /opt/reejudge/include /var/cache/reejudge/bundles /var/local/lib/isolate \
    && curl -fsSL https://raw.githubusercontent.com/MikeMirzayanov/testlib/68f9f300b6abebec82d2a68d8ca04394f2664fb/testlib.h -o /opt/reejudge/include/testlib.h \
    && chmod 644 /opt/reejudge/include/testlib.h

ENV WORKER_CONCURRENCY=1 \
    SANDBOX_MODE=isolate \
    ISOLATE_BOX_ID_OFFSET=0 \
    MAX_BUNDLE_CACHE_MB=2048 \
    GRACEFUL_SHUTDOWN_TIMEOUT_SECS=30 \
    PCH_DIR=/opt/reejudge/pch \
    BUNDLE_CACHE_DIR=/var/cache/reejudge/bundles \
    LANGUAGES_CONFIG_PATH=/opt/reejudge/languages.toml

COPY scripts/entrypoint.sh /opt/reejudge/entrypoint.sh
RUN chmod +x /opt/reejudge/entrypoint.sh

ENTRYPOINT ["/opt/reejudge/entrypoint.sh"]

FROM runtime AS linux-test
COPY --from=rust-builder /usr/local/cargo /usr/local/cargo
COPY --from=rust-builder /usr/local/rustup /usr/local/rustup
ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    PATH=/usr/local/cargo/bin:$PATH
WORKDIR /workspace
COPY Cargo.toml Cargo.lock languages.toml ./
COPY src ./src
COPY tests ./tests
ENTRYPOINT []
CMD ["cargo", "test", "--", "--ignored", "--nocapture"]
