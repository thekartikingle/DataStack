#!/bin/sh
set -eu

# Fail closed if runtime API key is missing, too short, placeholder, or contains unsafe characters.
if [ -z "${DATASTACK_API_KEY:-}" ]; then
  echo "ERROR: DATASTACK_API_KEY must be set at runtime." >&2
  exit 1
fi
case "${DATASTACK_API_KEY}" in
  replace_with_*|*[[:space:]]*|*\"*|*\'*|*\;*|*\\*|*\$*)
    echo "ERROR: DATASTACK_API_KEY contains disallowed characters or is a placeholder." >&2
    exit 1
    ;;
esac
if [ "${#DATASTACK_API_KEY}" -lt 32 ]; then
  echo "ERROR: DATASTACK_API_KEY must be at least 32 characters." >&2
  exit 1
fi

export DATASTACK_BACKEND_URL="${DATASTACK_BACKEND_URL:-http://api:8000}"
case "${DATASTACK_BACKEND_URL}" in
  http://api:8000|http://127.0.0.1:8000|http://localhost:8000)
    ;;
  *)
    echo "ERROR: DATASTACK_BACKEND_URL must target an approved internal/loopback DataStack backend." >&2
    exit 1
    ;;
esac

envsubst '${DATASTACK_BACKEND_URL} ${DATASTACK_API_KEY}' \
  < /etc/nginx/templates/default.conf.template \
  > /etc/nginx/conf.d/default.conf

nginx -t -c /etc/nginx/nginx.conf >/dev/null 2>&1 || {
  echo "ERROR: Generated Nginx configuration failed validation." >&2
  exit 1
}

exec nginx -g 'daemon off;'
