#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ $(id -u) == 0 || $(uname -m) != x86_64 ]]; then
  echo "Use a conta do serviço no Ubuntu x86_64, sem sudo no comando inicial."
  exit 1
fi
if [[ -d .deploy/active ]]; then cd .deploy/active; fi
test -f whatsapp/package-lock.json
if ! command -v node >/dev/null || ! command -v npm >/dev/null; then
  sudo apt-get update
  sudo apt-get install -y nodejs npm
fi
if ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 18 ? 0 : 1)'; then
  echo "Instale Node.js 18 ou superior e tente novamente."
  exit 1
fi
if ! command -v google-chrome-stable >/dev/null && ! command -v google-chrome >/dev/null; then
  echo "Instale Google Chrome estável para Linux (pacote .deb oficial) e repita o comando."
  echo "https://www.google.com/chrome/"
  exit 1
fi
npm --prefix whatsapp ci --omit=optional --ignore-scripts --no-audit --no-fund
node --test whatsapp/bridge.test.cjs
mkdir -p "$HOME/.config/monitoramento-inteligente"
touch "$HOME/.config/monitoramento-inteligente/whatsapp-enabled"
echo "Abra WhatsApp · Beta no painel e escolha Vincular por QR Code."
