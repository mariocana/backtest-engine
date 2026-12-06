# lab su Railway: il motore di backtest e l'API del Lab (lab/), con Postgres (DATABASE_URL).
# Variabili: DATABASE_URL, LAB_TOKEN_MARIO, LAB_TOKEN_AGENTE, PORT (Railway).
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
# pg_dump e pg_restore per l'export del database (lab/esporta_db.py): Debian trixie ha il client 17, come il
# Postgres del locale; un client più vecchio del server non esporta
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY . .
# Il codice delle strategie (dal DB) gira come questo utente, non come root: non legge l'ambiente del
# servizio (DATABASE_URL, token) da /proc/1/environ. Scrive solo la cache delle barre e la sua cartella.
RUN useradd --system --no-create-home --shell /usr/sbin/nologin strategia \
 && mkdir -p /app/.cache && chown strategia:strategia /app/.cache
# lab.avvia: su Railway "::" con un socket doppio IPv6 + IPv4 (la rete privata è IPv6, il controllo di salute
# può arrivare in IPv4); in Docker Compose HOST=0.0.0.0
CMD [".venv/bin/python", "-m", "lab.avvia"]
