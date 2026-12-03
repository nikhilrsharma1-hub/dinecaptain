FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY --from=ghcr.io/astral-sh/uv:0.8.22 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra onnx --no-install-project
COPY dcvision dcvision
RUN useradd --system --uid 10002 dcv
USER dcv
ENV PATH="/app/.venv/bin:$PATH"
ENTRYPOINT ["python", "-m", "dcvision"]
CMD ["run", "--help"]
