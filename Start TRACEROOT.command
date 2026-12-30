#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:$PATH"
if ! docker info >/dev/null 2>&1; then
  echo "Starting Docker Desktop…"
  open -a Docker
  for i in {1..60}; do
    if docker info >/dev/null 2>&1; then break; fi
    sleep 2
  done
fi
if ! curl -fsS http://127.0.0.1:8080/api/v1/ready >/dev/null 2>&1 || ! docker compose ps --status running --services | grep -qx frontend; then
  docker compose up -d --wait
fi
open http://127.0.0.1:8080/demo
