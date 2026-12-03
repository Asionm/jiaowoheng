# 默认使用国内镜像构建 Web；不构建 Android APK。
# 产物放在最后一层的 /bundle/web，由 compose 的 web-builder 服务导出到宿主机。
ARG PYTHON_IMAGE=m.daocloud.io/docker.io/library/python:3.13-slim
FROM ${PYTHON_IMAGE} AS flutter
ARG FLUTTER_VERSION=3.50.0
ARG FLUTTER_GIT_REPO=https://gitee.com/mirrors/flutter
ARG PUB_HOSTED_URL=https://pub.flutter-io.cn
ARG FLUTTER_STORAGE_BASE_URL=https://storage.flutter-io.cn
ARG DEBIAN_MIRROR=https://mirrors.tuna.tsinghua.edu.cn
ENV PATH="/opt/flutter/bin:${PATH}" \
    PUB_HOSTED_URL=${PUB_HOSTED_URL} \
    FLUTTER_STORAGE_BASE_URL=${FLUTTER_STORAGE_BASE_URL} \
    CI=true
# GitHub 走 HTTP/2 拉大仓库容易被掐断（curl 92 / early EOF），降到 HTTP/1.1 并整层重试。
RUN sed -i "s|http://deb.debian.org|${DEBIAN_MIRROR}|g; s|http://security.debian.org|${DEBIAN_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git unzip xz-utils libglu1-mesa \
    && rm -rf /var/lib/apt/lists/* \
    && git config --global http.version HTTP/1.1 \
    && git config --global http.postBuffer 524288000 \
    && for attempt in 1 2 3; do \
         rm -rf /opt/flutter; \
         if git clone --depth 1 --single-branch --branch "${FLUTTER_VERSION}" "${FLUTTER_GIT_REPO}" /opt/flutter; then break; fi; \
         if [ "$attempt" = 3 ]; then exit 1; fi; \
         sleep 15; \
       done \
    && flutter config --enable-web --no-analytics \
    && flutter precache --web
WORKDIR /build
COPY apps/client/pubspec.yaml apps/client/pubspec.lock ./
# 仅替换构建副本的托管地址，保留锁定版本与 SHA-256；仍严格检查锁文件。
RUN python -c 'import os,pathlib; p=pathlib.Path("pubspec.lock"); p.write_text(p.read_text().replace("https://pub.dev", os.environ["PUB_HOSTED_URL"].rstrip("/")))' \
    && flutter pub get --enforce-lockfile
COPY apps/client ./
RUN flutter build web --release --no-pub --no-web-resources-cdn
COPY demos/landing-scroll /site/demos/landing-scroll
COPY scripts/package_landing.py /site/scripts/package_landing.py
RUN python /site/scripts/package_landing.py /build/build/web

FROM ${PYTHON_IMAGE}
COPY --from=flutter /build/build/web /bundle/web
