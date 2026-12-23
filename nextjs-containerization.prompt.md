# Next.js Containerization Prompt

Use this prompt to containerize a Next.js project.
Read the entire file before starting. Adapt every section marked **[PROJECT-SPECIFIC]**.

---

## 1. Pre-Analysis Checklist

Before generating any Docker files, read and confirm the following from the project.

### 1.1 Package manager

Check `package.json` and lock files (`yarn.lock`, `package-lock.json`, `pnpm-lock.yaml`).
**[PROJECT-SPECIFIC]** Use the correct package manager: `yarn`, `npm`, or `pnpm`.

### 1.2 Node version

Check `.nvmrc`, `package.json#engines`, or any existing `Dockerfile`.
**[PROJECT-SPECIFIC]** Use the correct base image tag, e.g. `node:22-alpine`.

### 1.3 Build output

Confirm `next.config.ts` (or `.js`) contains:

```ts
output: "standalone";
distDir: "dist"; // if not set, Next.js defaults to .next/
```

### 1.4 Post-build script

- Check `package.json` scripts for `post-build`, `post-build:linux`, `post-build:win`.
- Read `build-scripts/post-build.sh` (or `.bat`) to understand what it copies where.
- The post-build script defines the final folder structure used by Docker:

| Folder                 | Contents                             | Used by                                   |
| ---------------------- | ------------------------------------ | ----------------------------------------- |
| `dist/standalone/`     | Full self-contained server           | Dockerfile.standalone, Dockerfile.db-init |
| `dist/backend/`        | Copy of standalone (backend only)    | Dockerfile.backend                        |
| `dist/static-content/` | `public/` + Next.js `static/` chunks | Dockerfile.static (nginx)                 |

### 1.5 Database — choose one variation

| Variation | Situation                                    |
| --------- | -------------------------------------------- |
| **A**     | No database / external API only              |
| **B**     | SQLite via Prisma                            |
| **C**     | SQLite via `better-sqlite3` only (no Prisma) |
| **D**     | PostgreSQL via Prisma                        |
| **E**     | PostgreSQL without Prisma                    |

### 1.6 Corporate proxy / custom CA certificate

If the build or runtime environment intercepts TLS (Cisco Umbrella, ZScaler, etc.),
HTTPS connections from Node.js, npm, or Prisma will fail with
`unable to get local issuer certificate`.

**Runtime certificates (app containers):**

- Place all certificate files (`.cer`, `.crt`, `.pem`) in the `data/certs/` folder
  on the host (same `data/` directory used for SQLite / shared data).
- Docker Compose mounts `data/certs/` as a **read-only volume** into every container
  that needs TLS trust, at `/app/certs/:ro`.
- Set `NODE_EXTRA_CA_CERTS` in the `.env` file pointing to the certificate inside the
  container, e.g. `NODE_EXTRA_CA_CERTS=/app/certs/CorporateCA.crt`.
- No `COPY` of certificates into Docker images — images stay portable; certificates
  are injected at runtime via the volume.

**Build-time certificates (Dockerfile.db-init — `npm install` / Prisma download):**

- `Dockerfile.db-init` runs `npm install` at **image build time**, so volumes are not
  available. If the build host is behind a TLS-intercepting proxy, uncomment the
  `COPY` + `update-ca-certificates` block in `Dockerfile.db-init` to bake the cert
  into the init image only.
- For all other Dockerfiles (standalone, backend, static) no build-time cert is needed
  because they only `COPY` pre-built artifacts — no network calls happen during build.

### 1.7 Prisma binary targets (cross-platform builds)

When building on Windows and running containers on Alpine Linux, Prisma will fail with
`PrismaClientInitializationError: Query Engine for linux-musl-openssl-3.0.x`.

Fix — update `schema.prisma` before building Docker images:

```prisma
generator client {
  provider      = "prisma-client-js"
  binaryTargets = ["native", "linux-musl-openssl-3.0.x"]
}
```

Then on the host: run `<package-manager> db:generate` → full yarn/npm build → post-build →
rebuild Docker images.

### 1.8 SQLite — database path inside containers

- If `server/database.ts` uses `path.join(process.cwd(), "data", "db.sqlite")`, the
  Docker volume **must** mount at `/app/data` (Next.js standalone sets `process.cwd()` to `/app`).
- `DATABASE_URL` must be `file:/app/data/<dbname>.db`.
- The Prisma CLI is **not** bundled in the Next.js standalone output — a separate
  `db-init` init container must install and run it.

### 1.9 SQLite — DB_DATA_PATH resolution

`DB_DATA_PATH` in `.env` is a bind-mount path resolved **from the directory where
`docker compose` is run** — which is the `docker/` folder, not the project root.

- `./data` → `<project-root>/docker/data/` ← **wrong**
- `../data` → `<project-root>/data/` ← **correct for dev**
- `/opt/myapp/data` → absolute path ← **recommended for production**

---

## 2. Host Build Steps (must run before building Docker images)

```bash
# 1 — Install dependencies
yarn install          # or: npm ci / pnpm install

# 2 — Build Next.js  (produces dist/ or .next/)
yarn build

# 3 — Post-process output for deployment
yarn post-build:linux     # Linux / macOS / WSL
# yarn post-build:win     # Windows CMD
```

After these three steps the following directories must exist on the host:

- `dist/standalone/`
- `dist/backend/`
- `dist/static-content/`

---

## 3. Deployment Modes

### Mode A — Standalone (single container)

```
[host port] ──► [app :PORT]
                  server.js (Next.js standalone)
                  /app/data/  (mounted volume — SQLite only)
```

### Mode B — Backend + Static (nginx + Node)

```
[host port] ──► [static/nginx :NGINX_PORT]
                  /assets, /_next/static/  ─── served from disk
                  everything else          ──► [backend :BACKEND_PORT]
                                                 server.js
                                                 /app/data/ (mounted volume — SQLite only)
```

---

## 4. File Structure to Generate

All Docker files go in a `docker/` subdirectory at the project root.
All `docker compose` commands run **from that `docker/` folder**.
Build context for all Dockerfiles is the **project root** (`context: ..`).

```
docker/
├── .env.example
├── .env                               (gitignored — copy from .env.example)
├── Dockerfile.standalone
├── Dockerfile.backend
├── Dockerfile.static
├── Dockerfile.db-init                 (Prisma only — Variation B or D)
├── nginx.conf.template
├── docker-compose.standalone.yml
├── docker-compose.backend-static.yml
└── <CorporateCA>.cer                  (only for Dockerfile.db-init build-time)

data/
└── certs/                             (host — CA certs mounted into containers)
    └── CorporateCA.crt                (.cer, .crt, .pem — any cert files)

.dockerignore                          (project root)
```

---

## 5. Environment Variables

### 5.1 All modes

```dotenv
PORT=3000
NODE_ENV=production
JWT_SECRET_KEY=change-me-strong-secret
CREDENTIALS_SECRET=change-me-strong-secret

# [PROJECT-SPECIFIC] Add all other env vars the app reads
```

### 5.2 SQLite (Variation B / C)

```dotenv
DATABASE_URL=file:/app/data/<dbname>.db
DB_DATA_PATH=../data        # host path — ../data points to <project-root>/data/
```

### 5.3 PostgreSQL (Variation D / E)

Two modes are supported — **set one or the other, never both**:

- **MODE 1 — Compose-managed postgres** (default): Set `POSTGRES_USER`,
  `POSTGRES_PASSWORD`, `POSTGRES_DB`. The compose file builds `DATABASE_URL`
  automatically.
- **MODE 2 — External / pre-existing postgres**: Set `DATABASE_URL` directly.
  All `POSTGRES_*` vars are ignored.

```dotenv
# ─── PostgreSQL ───────────────────────────────────────────────────────────────
# MODE 1: compose-managed postgres (compose builds DATABASE_URL from these)
POSTGRES_USER=app_user
POSTGRES_PASSWORD=change-me-strong-db-password
POSTGRES_DB=app_db
POSTGRES_DATA_PATH=../pgdata

# MODE 2: external postgres — uncomment the line below and remove MODE 1 vars.
# When DATABASE_URL is set, all POSTGRES_* vars above are ignored by the app.
# DATABASE_URL=postgresql://user:password@host:5432/dbname
```

### 5.4 Certificates

```dotenv
# Path to a CA certificate inside the container (mounted via volume from data/certs/).
# Leave empty or commented out if no custom CA is needed.
# NODE_EXTRA_CA_CERTS=/app/certs/CorporateCA.crt
```

### 5.5 Backend + Static mode extra

```dotenv
BACKEND_PORT=3001
NGINX_PORT=8080
```

---

## 6. Dockerfile Patterns

### 6.1 Dockerfile.standalone and Dockerfile.backend

```dockerfile
FROM node:22-alpine                           # [PROJECT-SPECIFIC]

# Required for native modules (better-sqlite3, bcrypt, etc.)
RUN apk add --no-cache libc6-compat

# No COPY of CA certs here — certificates are injected at runtime via a
# volume mount (data/certs/ → /app/certs/).  Set NODE_EXTRA_CA_CERTS in .env.

WORKDIR /app
COPY dist/standalone/ .       # use dist/backend/ for Dockerfile.backend

ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000                 # [PROJECT-SPECIFIC]

EXPOSE ${PORT}
CMD ["node", "server.js"]
```

### 6.2 Dockerfile.db-init (Prisma + SQLite — Variation B)

```dockerfile
FROM node:22-alpine

RUN apk add --no-cache libc6-compat ca-certificates

# ── Corporate CA (uncomment if build host is behind TLS-intercepting proxy) ──
# npm install below makes network calls, so the cert must be baked in.
# COPY docker/<CA>.cer /usr/local/share/ca-certificates/<CA>.crt
# RUN update-ca-certificates
# ENV NODE_EXTRA_CA_CERTS=/usr/local/share/ca-certificates/<CA>.crt
# ─────────────────────────────────────────────────────────────────────────────

WORKDIR /app
COPY prisma/ ./prisma/

# The Next.js standalone bundle does NOT include the Prisma CLI.
# Install it here so migrate deploy can run.
RUN npm install --save-dev prisma@<version>   # [PROJECT-SPECIFIC] match package.json

# DATABASE_URL is injected at runtime via compose environment block.
CMD ["node_modules/.bin/prisma", "migrate", "deploy"]
```

> **Why a separate init container?**
> `next build --output standalone` only bundles packages needed to serve pages —
> CLI tools like `prisma` are intentionally excluded. A dedicated container that
> installs the CLI, runs `migrate deploy`, and exits cleanly lets `depends_on:
condition: service_completed_successfully` guarantee migrations finish before the
> app starts.

### 6.3 Dockerfile.db-init (Prisma + PostgreSQL — Variation D)

Same as 6.2. Remove the `/app/data` SQLite volume — Prisma connects to the
`postgres` service over the Docker network instead.

### 6.4 Dockerfile.static (nginx)

```dockerfile
FROM nginx:alpine

RUN rm /etc/nginx/conf.d/default.conf

COPY dist/static-content/public/  /usr/share/nginx/html/public/
COPY dist/static-content/static/  /usr/share/nginx/html/static/

# The official nginx image runs envsubst on files in /etc/nginx/templates/
# at startup; result is written to /etc/nginx/conf.d/default.conf
COPY docker/nginx.conf.template /etc/nginx/templates/default.conf.template

# dollar=$ is required — envsubst has NO $$ escape sequence.
# Without it, $$http_upgrade → empty string, leaving bare $ that nginx rejects.
ENV NGINX_PORT=8080 \
    BACKEND_HOST=backend \
    BACKEND_PORT=3001 \
    dollar='$'

EXPOSE ${NGINX_PORT}
```

### 6.5 nginx.conf.template — rules

- Placed in `/etc/nginx/templates/` → written into `/etc/nginx/conf.d/` which is
  included **inside** the main `http {}` block. **Never add `worker_processes`,
  `events {}`, or `http {}` here** — only `server {}` blocks are valid.
- Use `${dollar}variable` for nginx runtime variables. `$$variable` is **not** an
  envsubst escape — it expands the env var `$variable` (empty string), leaving a
  bare `$` which nginx rejects as `invalid variable name`.

```nginx
server {
    listen       ${NGINX_PORT};
    server_name  localhost;

    location / {
        proxy_pass          http://${BACKEND_HOST}:${BACKEND_PORT};
        proxy_http_version  1.1;
        proxy_set_header    Upgrade    ${dollar}http_upgrade;
        proxy_set_header    Connection 'upgrade';
        proxy_set_header    Host       ${dollar}host;
        proxy_cache_bypass             ${dollar}http_upgrade;
    }

    location ~ ^/(images/|assets/|img/|js/|css/|static/|robots.txt|favicon.ico) {
        root        /usr/share/nginx/html/public;
        access_log  off;
        expires     max;
    }

    location ^~ /_next/static/ {
        alias      /usr/share/nginx/html/static/;
        try_files  ${dollar}uri =404;
    }

    location ^~ /static/ {
        alias      /usr/share/nginx/html/static/;
        try_files  ${dollar}uri =404;
    }
}
```

---

## 7. Docker Compose Patterns

### 7.1 Standalone + SQLite/Prisma (Variation B)

```yaml
name: <project-name>

services:
  db-init:
    container_name: <project-name>-db-init
    image: <project-name>-db-init:latest
    build:
      context: ..
      dockerfile: docker/Dockerfile.db-init
    env_file: .env
    environment:
      DATABASE_URL: "file:/app/data/<dbname>.db"
    volumes:
      - "${DB_DATA_PATH:-../data}:/app/data"
      - "${DB_DATA_PATH:-../data}/certs:/app/certs:ro" # CA certs
    restart: on-failure

  app:
    container_name: <project-name>-app
    image: <project-name>-app:latest
    build:
      context: ..
      dockerfile: docker/Dockerfile.standalone
    env_file: .env
    environment:
      NODE_ENV: production
      HOSTNAME: "0.0.0.0"
      PORT: "${PORT:-3000}"
      DATABASE_URL: "file:/app/data/<dbname>.db"
    volumes:
      - "${DB_DATA_PATH:-../data}:/app/data"
      - "${DB_DATA_PATH:-../data}/certs:/app/certs:ro" # CA certs
    ports:
      - "${PORT:-3000}:${PORT:-3000}"
    depends_on:
      db-init:
        condition: service_completed_successfully
    restart: unless-stopped
```

### 7.2 Standalone + PostgreSQL/Prisma (Variation D)

`DATABASE_URL` can be provided directly in `.env` (MODE 2 — external postgres).
If not set, compose builds it from `POSTGRES_USER`, `POSTGRES_PASSWORD`, and
`POSTGRES_DB` (MODE 1 — compose-managed postgres).

```yaml
name: <project-name>

# Helper anchor — resolves DATABASE_URL with fallback to compose-managed postgres
x-database-url: &database-url
  DATABASE_URL: "${DATABASE_URL:-postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}}"

services:
  postgres:
    container_name: <project-name>-postgres
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: "${POSTGRES_USER}"
      POSTGRES_PASSWORD: "${POSTGRES_PASSWORD}"
      POSTGRES_DB: "${POSTGRES_DB}"
    volumes:
      - "${POSTGRES_DATA_PATH:-../pgdata}:/var/lib/postgresql/data"
    networks:
      - app-net
    restart: unless-stopped
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 5s
      timeout: 5s
      retries: 10
    # NOTE: When using MODE 2 (external DATABASE_URL), this service can be
    # commented out or scaled to 0:  docker compose up -d --scale postgres=0

  db-init:
    container_name: <project-name>-db-init
    image: <project-name>-db-init:latest
    build:
      context: ..
      dockerfile: docker/Dockerfile.db-init
    env_file: .env
    environment:
      <<: *database-url
    volumes:
      - "${DB_DATA_PATH:-../data}/certs:/app/certs:ro" # CA certs
    networks:
      - app-net
    depends_on:
      postgres:
        condition: service_healthy
    restart: on-failure

  app:
    container_name: <project-name>-app
    image: <project-name>-app:latest
    build:
      context: ..
      dockerfile: docker/Dockerfile.standalone
    env_file: .env
    environment:
      NODE_ENV: production
      HOSTNAME: "0.0.0.0"
      PORT: "${PORT:-3000}"
      <<: *database-url
    volumes:
      - "${DB_DATA_PATH:-../data}/certs:/app/certs:ro" # CA certs
    ports:
      - "${PORT:-3000}:${PORT:-3000}"
    networks:
      - app-net
    depends_on:
      db-init:
        condition: service_completed_successfully
    restart: unless-stopped

networks:
  app-net:
    driver: bridge
```

> **MODE 2 usage:** set `DATABASE_URL` in `.env`, then either comment out the
> `postgres` service or run `docker compose up -d --scale postgres=0`. The
> `db-init` `depends_on` on `postgres` should also be removed when the postgres
> service is not present.

### 7.3 No database (Variation A / E)

Remove `db-init` and all `depends_on` / volume references to it.

### 7.4 Backend + Static additions (append to any pattern above)

Replace `app` with `backend` (using `Dockerfile.backend` and `BACKEND_PORT`),
add the `static` service, and wrap everything in `app-net`:

```yaml
  backend:
    container_name: <project-name>-backend
    image: <project-name>-backend:latest
    build:
      context: ..
      dockerfile: docker/Dockerfile.backend
    env_file: .env
    environment:
      NODE_ENV: production
      HOSTNAME: "0.0.0.0"
      PORT: "${BACKEND_PORT:-3001}"
      # + DATABASE_URL if applicable (use <<: *database-url anchor when DB is present)
    volumes:
      - "${DB_DATA_PATH:-../data}/certs:/app/certs:ro"      # CA certs
    ports:
      - "${BACKEND_PORT:-3001}:${BACKEND_PORT:-3001}"
    networks:
      - app-net
    depends_on:
      db-init:
        condition: service_completed_successfully   # remove if no db-init
    restart: unless-stopped

  static:
    container_name: <project-name>-static
    image: <project-name>-static:latest
    build:
      context: ..
      dockerfile: docker/Dockerfile.static
    environment:
      NGINX_PORT:    "${NGINX_PORT:-8080}"
      BACKEND_HOST:  "backend"
      BACKEND_PORT:  "${BACKEND_PORT:-3001}"
      dollar:        "$"
    ports:
      - "${NGINX_PORT:-8080}:${NGINX_PORT:-8080}"
    networks:
      - app-net
    depends_on:
      - backend
    restart: unless-stopped

networks:
  app-net:
    driver: bridge
```

---

## 8. .dockerignore (project root)

```
node_modules/
src/
public/

# NOTE: do NOT exclude prisma/ — Dockerfile.db-init copies it directly from project root

.next/
data/
build-scripts/
docs/
sample-data/

.git/
.gitignore

.env
.env.local
.env.production
.env.development

*.log
coverage/

.DS_Store
Thumbs.db
*.swp

# Explicitly keep what Dockerfiles need
!docker/nginx.conf.template
!docker/<CorporateCA>.cer       # only needed for db-init build-time cert
!dist/
```

---

## 9. Container and Image Naming

Set `name: <project-name>` at the top of each compose file.
Add both `container_name:` and `image:` to every **built** service, using the
matching `<project-name>-<service>` pattern so every image is uniquely named
(e.g. `myapp-backend`):

| Service    | `container_name`          | `image`                         | Mode        |
| ---------- | ------------------------- | ------------------------------- | ----------- |
| `db-init`  | `<project-name>-db-init`  | `<project-name>-db-init:latest` | any with DB |
| `app`      | `<project-name>-app`      | `<project-name>-app:latest`     | standalone  |
| `backend`  | `<project-name>-backend`  | `<project-name>-backend:latest` | split       |
| `static`   | `<project-name>-static`   | `<project-name>-static:latest`  | split       |
| `postgres` | `<project-name>-postgres` | `postgres:16-alpine` (pulled)   | PostgreSQL  |

Always set `image:` explicitly on built services. Without it, Compose auto-names
the built image from the project name and service, and the separator differs by
version (`<project>_<service>` on older Compose, `<project>-<service>` on newer).
Pinning `image:` gives a deterministic, unique name that stays identical across
`build`, `save`, `load`, and any registry push. Pulled images (e.g. `postgres`)
keep their upstream tag.

The `name:` key controls the Docker network name (`<project-name>_app-net`) and
volume name prefixes — overriding the default which uses the folder name.

---

## 10. Operational Commands

All commands run from the `docker/` folder.

```bash
# Build
docker compose -f docker-compose.standalone.yml build
docker compose -f docker-compose.backend-static.yml build

# Start (detached)
docker compose -f docker-compose.standalone.yml up -d

# Logs
docker compose -f docker-compose.standalone.yml logs -f

# Status
docker compose -f docker-compose.standalone.yml ps

# Stop (data preserved)
docker compose -f docker-compose.standalone.yml down

# Stop and wipe volumes  ⚠ destroys database
docker compose -f docker-compose.standalone.yml down -v

# Rebuild single service after code changes
docker compose -f docker-compose.standalone.yml build app
docker compose -f docker-compose.standalone.yml up -d --no-deps app
```

### Export images for transfer (no registry)

```bash
# List image names used by compose
docker compose -f docker-compose.standalone.yml config --images

# Save all to a single tar (Docker)
docker save \
  $(docker compose -f docker-compose.standalone.yml config --images) \
  -o export/app-images.tar

# Save all to a single tar (Podman)
podman save --format docker-archive \
  -o export/app-images.tar \
  $(podman compose -f docker-compose.standalone.yml config --images)
```

### Load and run on target machine

```bash
docker load -i export/app-images.tar      # or: podman load -i ...
docker compose -f docker-compose.standalone.yml up -d   # no --build needed
```

---

## 11. Known Issues and Fixes

| Error message                                                                | Root cause                                                                                 | Fix                                                                                                                  |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `statfs /mnt/.../docker/data: no such file`                                  | `DB_DATA_PATH=./data` resolves to `docker/data/` (compose file location), not project root | Use `DB_DATA_PATH=../data` or an absolute path                                                                       |
| `Cannot find module '/app/node_modules/.bin/prisma'`                         | Next.js standalone does not bundle CLI tools                                               | Use separate `Dockerfile.db-init` that installs the Prisma CLI directly                                              |
| `PrismaClientInitializationError: Query Engine for linux-musl-openssl-3.0.x` | Client generated on Windows; Alpine needs a different binary                               | Add `binaryTargets = ["native", "linux-musl-openssl-3.0.x"]` to `schema.prisma`, re-run `db:generate`, rebuild       |
| `unable to get local issuer certificate` (runtime)                           | Corporate TLS inspection CA not trusted by Node.js at runtime                              | Place cert in `data/certs/`, set `NODE_EXTRA_CA_CERTS=/app/certs/<file>` in `.env`; volume mounts it into containers |
| `unable to get local issuer certificate` (build — db-init)                   | `npm install` in Dockerfile.db-init fails behind corporate proxy                           | Uncomment `COPY`/`update-ca-certificates` block in `Dockerfile.db-init` (build-time only)                            |
| `"worker_processes" directive is not allowed here`                           | nginx template contains `worker_processes` / `http {}` — these are main-context only       | Template must contain **only** a `server {}` block                                                                   |
| `invalid variable name` (nginx)                                              | `$$http_upgrade` — envsubst has no `$$` escape; leaves bare `$`                            | Set `ENV dollar='$'` in Dockerfile; use `${dollar}http_upgrade` in template                                          |
| App crashes immediately (DB not ready)                                       | `depends_on` without `condition`                                                           | Use `condition: service_completed_successfully` for db-init; `condition: service_healthy` for postgres               |
| PostgreSQL not ready when db-init starts                                     | Race condition — container running ≠ postgres accepting connections                        | Add `healthcheck` with `pg_isready` to the postgres service                                                          |
| `podman compose` ignores `service_completed_successfully`                    | Older `podman-compose` (pip) does not support this condition                               | Upgrade to Podman 4.7+ with built-in compose, or use `podman-compose` ≥ 1.1                                          |
