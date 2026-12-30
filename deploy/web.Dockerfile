# Builds the React frontend and serves it with nginx, which also reverse-proxies the API.
# syntax=docker/dockerfile:1.7
FROM node:20-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi; npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY deploy/nginx/http.conf deploy/nginx/tls.conf deploy/nginx/app-locations.inc /etc/nginx/ea/
COPY --chmod=0755 deploy/nginx/40-ea-select-config.sh /docker-entrypoint.d/
COPY deploy/nginx/http.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80 443
