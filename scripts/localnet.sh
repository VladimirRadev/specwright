#!/usr/bin/env bash
# Start or stop a 3-node fast-blocks local subtensor chain on ws://127.0.0.1:9944.
# `down` deletes the chain state: it grows about 35 MB per minute in fast-blocks mode.
#
# With Docker: the official image ghcr.io/raofoundation/subtensor-localnet:devnet.
# Without Docker (WSL here: no Docker, no sudo, glibc 2.35 < the binary's 2.39): the same image's layers
# extracted to $SUBTENSOR_LOCALNET_DIR (rootfs/ + glibc/ + a loader wrapper named node-subtensor);
# see README "Local chain".
set -euo pipefail
IMAGE=ghcr.io/raofoundation/subtensor-localnet:devnet
DIR=${SUBTENSOR_LOCALNET_DIR:-$HOME/.local/share/subtensor-localnet}
STATE=${SW_LOCALNET_STATE:-${TMPDIR:-/tmp}/specwright-localnet}

case "${1:-}" in
up)
  if command -v docker >/dev/null; then
    docker run -d --rm --name sw_localnet -p 9944:9944 -p 9945:9945 "$IMAGE" True
    exit 0
  fi
  mkdir -p "$STATE"
  # The official start script with its /tmp/{one,two,three} state paths moved into $STATE.
  sed "s#/tmp/\(one\|two\|three\)#$STATE/\1#g" "$DIR/rootfs/scripts/localnet.sh" > "$DIR/rootfs/scripts/localnet-sw.sh"
  cd "$DIR/rootfs/scripts"
  BUILD_BINARY=0 LOCALNET_PID_FILE="$STATE/node.pids" setsid bash ./localnet-sw.sh True > "$STATE/node.log" 2>&1 &
  echo $! > "$STATE/launcher.pid"
  echo "localnet starting, log: $STATE/node.log"
  ;;
down)
  if command -v docker >/dev/null; then
    docker stop sw_localnet || true
    exit 0
  fi
  if [ -f "$STATE/launcher.pid" ]; then
    kill -TERM "$(cat "$STATE/launcher.pid")" 2>/dev/null || true
    for _ in $(seq 1 40); do
      alive=0
      for p in $(cat "$STATE/node.pids" 2>/dev/null); do kill -0 "$p" 2>/dev/null && alive=1; done
      [ "$alive" -eq 0 ] && break
      sleep 1
    done
  fi
  rm -rf "$STATE"
  echo "localnet stopped, state deleted"
  ;;
*)
  echo "usage: $0 up|down" >&2
  exit 2
  ;;
esac
