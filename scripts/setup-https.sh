#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
ip=${1:?Usage: bash scripts/setup-https.sh SERVER_IPV4}
python3 -c 'import ipaddress,sys; ipaddress.IPv4Address(sys.argv[1])' "$ip"
override=docker-compose.override.yml
[[ -s $override && ! -L $override && -s .env ]] || { echo "Expected existing .env and regular $override"; exit 1; }
tls="$PWD/.secrets/web-tls"
mkdir -p "$tls"
chmod 700 "$tls"
crt=$tls/web.crt
key=$tls/web.key
if [[ ! -e $crt && ! -e $key ]]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 365 -sha256 \
    -subj "/CN=$ip" -addext "subjectAltName=IP:$ip" -addext "basicConstraints=critical,CA:FALSE" \
    -addext "extendedKeyUsage=serverAuth" -keyout "$key" -out "$crt"
fi
chmod 600 "$key"
openssl x509 -in "$crt" -noout -dates -fingerprint -sha256
python3 - "$crt" "$key" "$ip" <<'PY'
import ssl,sys
cert,key,ip=sys.argv[1:]
ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert,key)
PY
openssl verify -partial_chain -trusted "$crt" -purpose sslserver -verify_ip "$ip" "$crt"
tmp=$(mktemp -d .https.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
cp "$override" "$tmp/next.yml"
if ! grep -qx '  # evade-https-managed' "$override"; then
  if grep -Eq '^  web:|^[^ #].*:' <(sed '/^services: *$/d' "$override"); then
    echo "Unexpected override structure. Existing web settings preserved." >&2
    exit 1
  fi
  cat >> "$tmp/next.yml" <<'YAML'

  # evade-https-managed
  web:
    ports:
      - "${EVADE_BIND_ADDRESS:-127.0.0.1}:443:443"
    volumes:
      - ./desktop/deploy/https.conf:/etc/nginx/conf.d/default.conf:ro
      - ./.secrets/web-tls:/etc/evade-tls:ro
    healthcheck:
      test: ["CMD", "wget", "--spider", "-q", "http://127.0.0.1/nginx-health"]
YAML
fi
docker compose -f docker-compose.yml -f "$tmp/next.yml" config -q
docker compose -f docker-compose.yml -f "$tmp/next.yml" run --rm --no-deps web nginx -t
backup=$(mktemp -d "$HOME/evade-web-backup.XXXXXXXX")
cp "$override" "$backup/"
echo "Backup: $backup"
mv "$tmp/next.yml" "$override"
compose=(docker compose -f docker-compose.yml -f "$override")
if ! "${compose[@]}" up -d --no-deps --force-recreate --wait web ||
   ! curl --noproxy '*' -fsS --max-time 10 --cacert "$crt" "https://$ip/auth/providers"; then
  echo "HTTPS failed. Restoring previous override." >&2
  cp "$backup/$override" "$override"
  "${compose[@]}" up -d --no-deps --force-recreate --wait web
  exit 1
fi
printf '\nEvaDE https://%s/\nPublic certificate: %s\n' "$ip" "$crt"
