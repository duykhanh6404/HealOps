#!/usr/bin/env bash
set -euo pipefail
echo "Waiting for HealOps stack..."
for url in \
  http://localhost:8080/health \
  http://localhost:8101/health \
  http://localhost:8102/health \
  http://localhost:8103/health \
  http://localhost:8200/health
do
  echo -n "  $url "
  for i in $(seq 1 60); do
    if curl -sf "$url" >/dev/null 2>&1; then
      echo "OK"
      break
    fi
    if [ "$i" -eq 60 ]; then
      echo "TIMEOUT"
      exit 1
    fi
    sleep 3
  done
done
echo "Stack ready."
