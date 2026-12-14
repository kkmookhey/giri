FROM python:3.12.13-bookworm@sha256:3cd9086bdb30f7c9bc08a3fa621d9842e0d3f6f9291aeb4677e0547817c10b12 AS compile
WORKDIR /opt/giri
COPY .python-version requirements.lock requirements-cuda.lock models.lock ./
COPY scripts/setup.py scripts/models.py scripts/
COPY scrubber/ner/runtime.c scrubber/ner/
COPY scrubber/ocr/image.c scrubber/ocr/
RUN GIRI_EXTERNAL_MODELS=1 GIRI_CUDA_BUILD=1 python3.12 -I scripts/setup.py

FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2
WORKDIR /opt/giri
COPY --from=compile /opt/giri/build/deps build/deps
COPY .python-version requirements.lock requirements-cuda.lock models.lock scrub LICENSE THIRD-PARTY.md ./
COPY scripts/offline scripts/smoke.sh scripts/
COPY scrubber scrubber
COPY testpack testpack
COPY tests/fixtures tests/fixtures
ENV PYTHON=python3.12 GIRI_DEVICE=cpu HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
USER 65532:65532
ENTRYPOINT ["/opt/giri/scrub"]
CMD ["--help"]
