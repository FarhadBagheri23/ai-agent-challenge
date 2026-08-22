# syntax=docker/dockerfile:1
FROM node:22-alpine AS builder

WORKDIR /app
ENV COREPACK_NPM_REGISTRY=https://registry.npmmirror.com
RUN npm config set registry https://registry.npmmirror.com
RUN corepack enable pnpm
RUN pnpm config set registry https://registry.npmmirror.com

# Dependencies first: this layer is cached until the lockfile changes.
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY . .
RUN pnpm build


FROM nginx:1.27-alpine AS runtime

COPY --from=builder /app/dist /usr/share/nginx/html

# Inlined rather than a separate conf file: one less file to keep in step with
# compose.
RUN printf '%s\n' \
    'server {' \
    '  listen 80;' \
    '  server_name _;' \
    '  root /usr/share/nginx/html;' \
    '  client_max_body_size 10m;  # keep in step with MAX_UPLOAD_BYTES' \
    '  location /api/ {' \
    '    proxy_pass http://backend:8000/api/;' \
    '    proxy_buffering off;' \
    '    # Without these the backend sees this container as the client, and the' \
    '    # per-client rate limit becomes one global bucket for the whole world.' \
    '    proxy_set_header Host $host;' \
    '    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;' \
    '    proxy_set_header X-Forwarded-Proto $scheme;' \
    '  }' \
    '  location / { try_files $uri /index.html; }' \
    '}' > /etc/nginx/conf.d/default.conf

# nginx:alpine already runs workers as the unprivileged nginx user.
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
    CMD wget -qO- http://localhost/ >/dev/null || exit 1
