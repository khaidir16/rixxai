#!/usr/bin/env bash
# Jalankan RixxAI di mesin ini dan terbitkan lewat tunnel srv.us.
#
# srv.us gratis dan tanpa akun. Alamat publiknya diturunkan dari kunci SSH,
# jadi alamat itu tetap selama kunci yang sama dipakai. Aplikasi dan tunnel
# dinyalakan ulang otomatis bila salah satunya berhenti.
#
# Pakai: bash scripts/serve-devbox.sh
set -u
cd "$(dirname "$0")/.."

PORT="${PORT:-8790}"
TUNNEL_KEY="${TUNNEL_KEY:-$HOME/.config/rixxai/tunnel_ed25519}"
mkdir -p .run

if [ ! -f "$TUNNEL_KEY" ]; then
  mkdir -p "$(dirname "$TUNNEL_KEY")"
  ssh-keygen -q -t ed25519 -N '' -C rixxai-tunnel -f "$TUNNEL_KEY"
fi

# srv.us tidak meneruskan alamat IP pengunjung, sehingga semua pengunjung
# terhitung sebagai satu klien. Batas per klien di bawah ini berlaku untuk
# semua pengunjung sekaligus.
export CHAT_RATE_PER_MINUTE="${CHAT_RATE_PER_MINUTE:-60}"
export EMBED_RATE_PER_MINUTE="${EMBED_RATE_PER_MINUTE:-120}"
export DOCUMENT_RATE_PER_10_MINUTES="${DOCUMENT_RATE_PER_10_MINUTES:-30}"
export MAX_TICKETS_PER_CLIENT="${MAX_TICKETS_PER_CLIENT:-12}"

run_app() {
  while true; do
    .venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port "$PORT" \
      --log-level warning >> .run/app.log 2>&1
    sleep 2
  done
}

run_tunnel() {
  while true; do
    ssh -i "$TUNNEL_KEY" -o IdentitiesOnly=yes -o BatchMode=yes \
      -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=.run/known_hosts \
      -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes \
      -T -R "1:127.0.0.1:$PORT" srv.us > .run/tunnel.log 2>&1
    sleep 5
  done
}

trap 'kill 0' EXIT INT TERM
run_app &
run_tunnel &
wait
