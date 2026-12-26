# Docker Desktop compatibility

WHAXON ships Compose profiles that are portable to Docker Desktop:

- `docker-compose.yml`: base profile
- `docker-compose.postgres.yml`: external PostgreSQL profile
- `docker-compose.reverse-proxy.yml`: hardened reverse-proxy profile

## Qualification

On Docker Desktop, enable the Linux container engine and run:

```bash
docker compose -f docker-compose.yml config --quiet
WHAXON_POSTGRES_PASSWORD='local-qualification-only' \
  docker compose -f docker-compose.postgres.yml config --quiet
docker compose -f docker-compose.reverse-proxy.yml config --quiet
```

The repository workflow validates the Compose schemas on Linux. A Docker Desktop
manual run is still required for final A240 acceptance because this repository
does not infer Windows/macOS Desktop behavior from a Linux runner.
