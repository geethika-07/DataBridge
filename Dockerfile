# DataBridge server image (stdio MCP server).
# Not started automatically. See docker-compose.yml (profile "server").
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 databridge

COPY pyproject.toml README.md constraints.txt ./
COPY src ./src
RUN pip install --constraint constraints.txt .

USER databridge

# stdio transport: the MCP client talks to the process over stdin/stdout.
ENTRYPOINT ["databridge"]
