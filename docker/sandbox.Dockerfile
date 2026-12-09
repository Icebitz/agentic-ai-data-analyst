# Minimal image for restricted Python execution. No pip, no network tools, non-root user.
FROM python:3.12-slim
RUN rm -rf /usr/local/lib/python3.12/site-packages/pip* /usr/local/bin/pip* \
    && mkdir -p /sandbox/input /sandbox/output \
    && chown 65534:65534 /sandbox/output
USER 65534:65534
WORKDIR /sandbox
CMD ["python", "-I", "-c", "print('sandbox ready')"]
