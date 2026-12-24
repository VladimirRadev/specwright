#!/usr/bin/env bash
# Start, stop or check the Specwright neurons on Bittensor testnet subnet 698, one background process each.
#   scripts/testnet.sh start | stop | restart | status | snapshot | cron
# Processes are detached (setsid + nohup), so they outlive the shell that started them. State, logs, pid files
# and validator reports live in $SW_HOME (default ~/.cache/specwright-testnet); keys in the wallet path of
# scripts/neuron.py. After a reboot, the user crontab line printed by `scripts/testnet.sh cron` starts them again.
set -u
REPO=$(cd "$(dirname "$0")/.." && pwd)
NETUID=698
WALLET=bt2026
WALLET_PATH=$HOME/.config/hackathons/bittensor/wallets
SW=${SW_HOME:-$HOME/.cache/specwright-testnet}
PY=${SW_PYTHON:-$HOME/.venvs/bittensor/bin/python}
export PATH="$HOME/.foundry/bin:$HOME/.local/bin:$(dirname "$PY"):/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" # /opt/homebrew/bin: gh on macOS
unset PYTHONPATH
G=gist:VladimirRadev

# name|arguments of scripts/neuron.py. A round is 300 blocks to the deadline + 60 blocks of reveal = one tempo.
# --kinds: the contracts the rounds take in turn (round number modulo their count). `--kinds erc20` goes back to tokens only.
NEURONS=(
  "owner|owner --hotkey owner --publish $G/c74471beb0a86d8bce81c42ccda5d9e7 --window 300 --reveal-window 60 --kinds erc20,lending,vesting,auction"
  "validator|validator --hotkey validator --state $SW/validator.json --reports $SW/reports"
  # The owner hotkey holds most of the subnet's stake weight (owner cut), so Yuma consensus follows its weights:
  # it runs the same validator code. Its stake weight is also delegated to `validator` as a childkey.
  "ownerval|validator --hotkey owner --state $SW/ownerval.json --reports $SW/reports-owner"
  "miner1|miner --hotkey miner1 --strategy template --publish $G/f0a1b590500aa21fdbcd6675310ecdf2 --state $SW/miner1.json"
  "pinned|miner --hotkey pinned --strategy pinned --publish $G/4613c0ee37bab316efdc1c2ac26e5ab3 --state $SW/pinned.json"
  "copier|miner --hotkey copier --strategy copier --publish $G/6024150a00a0d0d9f87ecc19f0f19e14 --state $SW/copier.json"
  # The double hands in 25 blocks (about 5 minutes) after a round opens: in the first round of a new kind no validator knows
  # miner1's suite yet, and whoever commits first keeps the points. The pair earns the same either way.
  "sybil|miner --hotkey sybil --strategy sybil --publish $G/4e93bc3bea7ad3c19c6b22616d9d4847 --state $SW/sybil.json --poll 30 --delay 25"
  "fingerprint|miner --hotkey fingerprint --strategy fingerprint --publish $G/dfd85a8e66f1098156ba6f50445b13b0 --state $SW/fingerprint.json"
)

# a pid file left over from before a reboot may name an unrelated process, so the command line is checked too
running() { [ -f "$SW/$1.pid" ] && ps -p "$(cat "$SW/$1.pid")" -o command= 2>/dev/null | grep -q "neuron.py"; }
# setsid exists on Linux only; on macOS nohup alone detaches enough (the parent shell exits, launchd adopts the child)
SETSID=$(command -v setsid || true)

start() {
  mkdir -p "$SW/logs" && chmod 700 "$SW"
  for n in "${NEURONS[@]}"; do
    name=${n%%|*}
    if running "$name"; then echo "$name: already running (pid $(cat "$SW/$name.pid"))"; continue; fi
    # shellcheck disable=SC2086  # the argument string is split on purpose
    $SETSID nohup "$PY" "$REPO/scripts/neuron.py" ${n#*|} --network test --netuid $NETUID --wallet $WALLET \
      --wallet-path "$WALLET_PATH" >> "$SW/logs/$name.log" 2>&1 < /dev/null &
    echo $! > "$SW/$name.pid"
    echo "$name: started (pid $!)"
  done
}

stop() {
  for n in "${NEURONS[@]}"; do
    name=${n%%|*}
    if running "$name"; then
      pid=$(cat "$SW/$name.pid"); kill "$pid"
      for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
      kill -9 "$pid" 2>/dev/null
      echo "$name: stopped"
    fi
    rm -f "$SW/$name.pid"
  done
}

status() {
  for n in "${NEURONS[@]}"; do
    name=${n%%|*}
    if running "$name"; then state="running pid $(cat "$SW/$name.pid")"; else state="STOPPED"; fi
    printf '%-12s %-18s %s\n' "$name" "$state" "$(grep -v '^ ' "$SW/logs/$name.log" 2>/dev/null | tail -1 | cut -c1-110)"
  done
  "$PY" - "$NETUID" "$WALLET_PATH/$WALLET/hotkeys" <<'EOF'
import json, sys
from pathlib import Path
import bittensor as bt
netuid, hk_dir = int(sys.argv[1]), Path(sys.argv[2])
names = {json.loads(p.read_text())["ss58Address"]: p.name[:-7] for p in hk_dir.glob("*pub.txt")}
mg = bt.Subtensor("test").subnets.metagraph(netuid=netuid, commitments=False)
print(f"subnet {netuid} at block {mg.block}")
for n in mg.neurons:
    print(f"  uid {n.uid:2d} {names.get(n.hotkey, n.hotkey[:12]):12s} incentive {n.incentive:.4f}  dividends {n.dividends:.4f}")
EOF
}

snapshot() {  # evidence for the repo: validator round reports, hotkey -> role, a metagraph reading
  out=$REPO/evidence/testnet-$NETUID
  mkdir -p "$out/ownerval" && cp "$SW"/reports/round*.json "$out"/ 2>/dev/null
  cp "$SW"/reports-owner/round*.json "$out"/ownerval/ 2>/dev/null  # same code on the owner hotkey: a second record
  "$PY" -c 'import json, sys, pathlib; print(json.dumps({json.loads(p.read_text())["ss58Address"]: p.name[:-7]
    for p in sorted(pathlib.Path(sys.argv[1]).glob("*pub.txt"))}, indent=1))' "$WALLET_PATH/$WALLET/hotkeys" > "$out/names.json"
  { date -u '+%F %T UTC'; status | grep -v '^[a-z0-9]* *\(running\|STOPPED\)'; } > "$out/metagraph.txt"
  echo "wrote $out"
}

case "${1:-status}" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) status ;;
  snapshot) snapshot ;;
  cron) echo "@reboot sleep 60 && $REPO/scripts/testnet.sh start >> $SW/boot.log 2>&1" ;;
  *) echo "usage: $0 start|stop|restart|status|snapshot|cron"; exit 2 ;;
esac
