# libfaketime, built without its shared-memory feature (FAKE_STATELESS), which would otherwise
# put a FAKETIME_SHARED variable into every process's environment. 0.9.14 or later is needed for
# file dates: earlier versions don't intercept statx(), which ls, stat, tar and Python use.
# The sed turns on its handling of times that programs set (touch, tar -x) without the FAKE_UTIME
# variable. Otherwise a touched file is shifted twice: once when written, again when read.
FROM debian:13.8-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS faketime
RUN apt-get update && apt-get install -y --no-install-recommends gcc make libc6-dev curl ca-certificates
RUN curl -fsSL -o /tmp/lft.tar.gz https://github.com/wolfcw/libfaketime/archive/refs/tags/v0.9.14.tar.gz \
 && echo "d6468957b11bae8e541524ad43f2cdf91e5d87c8996183897c0499856024c90c  /tmp/lft.tar.gz" | sha256sum -c \
 && tar -xzf /tmp/lft.tar.gz -C /tmp \
 && grep -q '^static int fake_utime_disabled = 1;' /tmp/libfaketime-0.9.14/src/libfaketime.c \
 && sed -i 's/^static int fake_utime_disabled = 1;/static int fake_utime_disabled = 0;/' /tmp/libfaketime-0.9.14/src/libfaketime.c \
 && make -C /tmp/libfaketime-0.9.14/src libfaketime.so.1 FAKETIME_COMPILE_CFLAGS="-DFAKE_STATELESS -Wno-error"

FROM debian:13.8-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
COPY --from=faketime /tmp/libfaketime-0.9.14/src/libfaketime.so.1 /usr/local/lib/faketime/libfaketime.so.1
RUN apt-get update \
 && apt-get install -y --no-install-recommends bash git python3 curl ca-certificates coreutils procps tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && ln -sf /usr/share/zoneinfo/Asia/Kolkata /etc/localtime \
 && echo Asia/Kolkata > /etc/timezone \
 && echo /usr/local/lib/faketime/libfaketime.so.1 > /etc/ld.so.preload \
 && echo +0 > /etc/faketimerc \
 && useradd -M -u 1000 -s /bin/bash dev \
 && install -d -o dev -g dev /home/dev

ENV TZ=Asia/Kolkata
USER dev
WORKDIR /home/dev
CMD ["sleep", "infinity"]
