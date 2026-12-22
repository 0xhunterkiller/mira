# libfaketime, built without its shared-memory feature (FAKE_STATELESS), which would otherwise
# put a FAKETIME_SHARED variable into every process's environment.
FROM debian:13.8-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS faketime
RUN apt-get update && apt-get install -y --no-install-recommends gcc make libc6-dev curl ca-certificates
RUN curl -fsSL -o /tmp/lft.tar.gz https://github.com/wolfcw/libfaketime/archive/refs/tags/v0.9.10.tar.gz \
 && echo "729ad33b9c750a50d9c68e97b90499680a74afd1568d859c574c0fe56fe7947f  /tmp/lft.tar.gz" | sha256sum -c \
 && tar -xzf /tmp/lft.tar.gz -C /tmp \
 && make -C /tmp/libfaketime-0.9.10/src libfaketime.so.1 FAKETIME_COMPILE_CFLAGS="-DFAKE_STATELESS -Wno-error"

FROM debian:13.8-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
COPY --from=faketime /tmp/libfaketime-0.9.10/src/libfaketime.so.1 /usr/local/lib/faketime/libfaketime.so.1
RUN apt-get update \
 && apt-get install -y --no-install-recommends bash git python3 curl ca-certificates coreutils procps tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && ln -sf /usr/share/zoneinfo/Asia/Kolkata /etc/localtime \
 && echo Asia/Kolkata > /etc/timezone \
 && echo /usr/local/lib/faketime/libfaketime.so.1 > /etc/ld.so.preload \
 && echo +0 > /etc/faketimerc \
 && useradd -m -u 1000 -s /bin/bash dev

ENV TZ=Asia/Kolkata
USER dev
WORKDIR /home/dev
CMD ["sleep", "infinity"]
