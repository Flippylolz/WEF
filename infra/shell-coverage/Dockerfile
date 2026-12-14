# Test-only tooling. No repository source enters this build context or image.
FROM python:3.15.0-slim-bookworm@sha256:0e019bbdfb5d9874cb2389f1c2884b64aa2ac97c99960b5bc521cef978c0617d AS python
# This immutable digest reports v44-pre-test3-2-gf65e; no floating binary is used.
FROM kcov/kcov:latest@sha256:328f4a26c7332eeb9939c43183115d53335f1e0062a2b5b0cf0333f3e1970d41
COPY --from=python /usr/local/bin/python3.15 /usr/local/bin/python3.15
COPY --from=python /usr/local/lib/libpython3.15.so.1.0 /usr/local/lib/
COPY --from=python /usr/local/lib/python3.15 /usr/local/lib/python3.15
RUN ln -sfn python3.15 /usr/local/bin/python3 \
    && ln -sfn python3.15 /usr/local/bin/python \
    && ldconfig \
    && python3 -c 'import sys, ssl, hashlib, sqlite3, ctypes; assert sys.version_info[:3] == (3, 15, 0); print(sys.version)' \
    && kcov --version
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["/usr/local/bin/kcov"]
