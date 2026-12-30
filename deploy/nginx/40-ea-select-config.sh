#!/bin/sh
# Chooses the HTTP or HTTPS server configuration at container start (run by the nginx image's entrypoint).
#   TLS_MODE=on   HTTPS with /etc/nginx/certs/tls.crt + tls.key (refuses to start without them)
#   TLS_MODE=off  plain HTTP, for use behind a TLS-terminating load balancer
#   TLS_MODE=auto (default) HTTPS when a certificate is mounted, otherwise HTTP
set -eu
MODE="${TLS_MODE:-auto}"
CERT=/etc/nginx/certs/tls.crt
KEY=/etc/nginx/certs/tls.key
have_cert() { [ -s "$CERT" ] && [ -s "$KEY" ]; }
case "$MODE" in
  on)
    have_cert || { echo "TLS_MODE=on but $CERT / $KEY are missing (see README: TLS)" >&2; exit 1; }
    cp /etc/nginx/ea/tls.conf /etc/nginx/conf.d/default.conf ;;
  off)
    cp /etc/nginx/ea/http.conf /etc/nginx/conf.d/default.conf ;;
  auto)
    if have_cert; then cp /etc/nginx/ea/tls.conf /etc/nginx/conf.d/default.conf
    else cp /etc/nginx/ea/http.conf /etc/nginx/conf.d/default.conf; fi ;;
  *) echo "TLS_MODE must be on, off or auto" >&2; exit 1 ;;
esac
# The HTTP->HTTPS redirect must name the published HTTPS port when it is not 443.
PORT="${PUBLIC_HTTPS_PORT:-443}"
SUFFIX=":${PORT}"; [ "$PORT" = "443" ] && SUFFIX=""
sed -i "s|__HTTPS_PORT_SUFFIX__|${SUFFIX}|g" /etc/nginx/conf.d/default.conf
if grep -q "listen 443" /etc/nginx/conf.d/default.conf; then echo "ea: HTTPS enabled"; else echo "ea: plain HTTP (TLS_MODE=$MODE)"; fi
