#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
project=$(pwd -P)
source /etc/os-release
if [[ "$ID" != ubuntu || ( "$VERSION_ID" != 24.04 && "$VERSION_ID" != 26.04 ) || "$(uname -m)" != x86_64 ]]; then
  echo "Este instalador requer Ubuntu 24.04 ou 26.04 x86_64."
  exit 1
fi
if [[ $EUID == 0 || ! "$project" =~ ^/[a-zA-Z0-9._/-]+$ ]]; then
  echo "Execute como usuário comum com sudo, em um caminho sem espaços ou caracteres especiais."
  exit 1
fi
service=monitoramento-inteligente
previous=$(systemctl show "$service" -p WorkingDirectory --value 2>/dev/null || true)
if [[ -n "$previous" && "$previous" != "$project" ]]; then
  echo "Já existe uma instalação em $previous. Use essa pasta para preservar seus dados."
  exit 1
fi
echo "1/4 • Instalando bibliotecas"
sudo apt-get update
sudo apt-get install -y python3-venv libgl1 libglib2.0-0t64 libportaudio2 curl git iproute2 openssl ca-certificates
echo "2/4 • Preparando Python e modelos"
mkdir -p data .deploy
chmod 700 data .deploy
export GLB_PYTHON=/usr/bin/python3.12
if [[ "$VERSION_ID" == 26.04 ]]; then
  /usr/bin/python3 -m venv .deploy/bootstrap
  .deploy/bootstrap/bin/python -m pip install --only-binary=:all: uv==0.14.0
  export UV_PYTHON_INSTALL_DIR="$project/.deploy/python"
  .deploy/bootstrap/bin/uv python install --no-bin 3.12
  GLB_PYTHON=$(.deploy/bootstrap/bin/uv python find --managed-python 3.12)
fi
"$GLB_PYTHON" -c 'import sys; assert sys.version_info[:2] == (3,12)'
bash prepare.sh
.venv/bin/python -c 'from app import create_pose, create_auxiliary; create_pose().close(); create_auxiliary("objects").close(); create_auxiliary("face").close()'
.venv/bin/python plates.py || echo "Modelos de placas indisponíveis. Confira a rede antes de ativar a leitura."
lan=${MONITOR_LAN:-$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src"){print $(i+1);exit}}' || true)}
if ! .venv/bin/python -c 'import access,sys;sys.exit(not access.private_ipv4(sys.argv[1]))' "$lan"; then
  echo "Sem IPv4 privado detectado. Painel disponível apenas no servidor."
  lan=""
fi
if [[ -n "$lan" ]]; then
  if [[ ! -s data/server.key ]] || ! openssl x509 -in data/server.pem -noout -checkip "$lan" 2>/dev/null | grep -q 'does match' || ! openssl x509 -in data/server.pem -noout -checkend 86400 >/dev/null; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 365 -subj "/CN=GLB Solutions" \
      -addext "subjectAltName=IP:$lan,IP:127.0.0.1,DNS:localhost" \
      -keyout data/server.key -out data/server.pem
  fi
  .venv/bin/python - <<'PY'
from pathlib import Path
import access, secrets
folder = Path("data")
code = folder/"setup-code"
if not access.Accounts(folder).initialized() and not code.exists():
    code.write_text(secrets.token_hex(8))
PY
fi
echo "3/4 • Instalando o serviço"
sudo tee /etc/systemd/system/monitoramento-inteligente.service >/dev/null <<UNIT
[Unit]
Description=GLB Solutions
After=network-online.target
Wants=network-online.target

[Service]
User=$(id -un)
SupplementaryGroups=video
WorkingDirectory=$project
Environment=MONITOR_LAN=$lan
Environment=MONITOR_DATA=$project/data
Environment=GLB_PYTHON=$GLB_PYTHON
EnvironmentFile=-/etc/monitoramento-inteligente.env
ExecStart=$GLB_PYTHON $project/serve.py
Restart=on-failure
RestartSec=5
TimeoutStopSec=30
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable "$service"
sudo systemctl restart "$service"
echo "4/4 • Verificando o painel"
url=http://127.0.0.1:8766
options=()
if [[ -n "$lan" ]]; then
  url="https://$lan:8766"
  options=(--cacert "$project/data/server.pem")
fi
for attempt in {1..45}; do
  code=$(curl --noproxy '*' --max-time 2 -s -o /dev/null -w '%{http_code}' "${options[@]}" "$url/api/status" || true)
  if [[ "$code" == 401 ]] && sudo systemctl is-active --quiet "$service"; then
    echo "Abra no navegador: $url"
    if [[ -n "$lan" ]]; then
      echo "Confira a impressão digital do certificado no navegador:"
      openssl x509 -in data/server.pem -noout -fingerprint -sha256
      if [[ -s data/setup-code && -z "${CI:-}" ]]; then
        echo "Código de instalação para o primeiro acesso: $(cat data/setup-code)"
      fi
    fi
    exit 0
  fi
  sleep 1
done
sudo journalctl -u "$service" -n 30 --no-pager
exit 1
