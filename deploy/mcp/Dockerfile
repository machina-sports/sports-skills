# Remote sports-skills MCP server (streamable HTTP at /mcp, health at /healthz).
# Build from the repository root:
#   docker build -f deploy/mcp/Dockerfile -t sports-skills-mcp .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    # Disk caches some modules keep (football seasons) need a writable home.
    HOME=/home/app

RUN useradd --create-home --uid 10001 app
WORKDIR /src
COPY pyproject.toml README_PYPI.md LICENSE ./
COPY src ./src
RUN pip install ".[mcp]" && rm -rf /src

USER app
WORKDIR /home/app
EXPOSE 8000

# Set SPORTS_SKILLS_MCP_ALLOWED_HOSTS to the public host name, and
# SPORTS_SKILLS_MCP_FORWARDED_HOPS to the number of proxies in front (ingress = 1).
CMD ["sports-skills", "mcp", "--http", "--host", "0.0.0.0", "--port", "8000"]
