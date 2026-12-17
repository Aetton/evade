#!/usr/bin/env bash
# Run after git pull --ff-only. Requires HTTPS on the external web endpoint.
set -euo pipefail
umask 077
cd /opt/evade
die() { echo "$*" >&2; exit 1; }
[[ $# == 4 ]] || die "Usage: bash scripts/setup-ad.sh DC_HOST DC_IP UPN_SUFFIX BASE_DN"
host=$1 ip=$2 domain=$3 base=$4
[[ $host =~ ^[a-zA-Z0-9.-]+$ && $ip =~ ^[0-9.]+$ && $domain =~ ^[a-zA-Z0-9.-]+$ && $base =~ ^[A-Za-z0-9=,._-]+$ ]] || die "Проверь параметры AD"
for f in .env docker-compose.yml docker-compose.override.yml backend/app/ad_tls.py certs/internal-ca.crt; do
  [[ -s $f ]] || die "Нет $f. Проверь каталог и обнови main."
done
[[ ! -L .env && ! -L docker-compose.override.yml ]] || die "Конфиги не должны быть симлинками"
unset COMPOSE_FILE EVADE_AD_HOST EVADE_AD_IP EVADE_AD_DOMAIN EVADE_AD_BASE EVADE_AD_CA EVADE_AD_CERT EVADE_COOKIE_SECURE
compose=(docker compose -f docker-compose.yml -f docker-compose.override.yml)
"${compose[@]}" config -q
tmp=$(mktemp -d .ad-setup.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
probe() {
  timeout 12 openssl s_client -connect "$ip:636" -servername "$host" -verify_hostname "$host" \
    -verify_return_error -no-CApath -no-CAstore -CAfile "$@" </dev/null >"$tmp/tls" 2>&1
}
ca=/etc/ssl/certs/internal-ca.crt
pin=no
if probe certs/internal-ca.crt; then
  echo "Internal CA подтверждает контроллер. dc.pem не нужен."
else
  echo "Проверяю dc.pem"
  [[ -s dc.pem ]] || die "CA не подошёл, dc.pem отсутствует"
  probe dc.pem -partial_chain || { tail -12 "$tmp/tls"; die "Ошибка TLS"; }
  openssl x509 -in dc.pem -noout -fingerprint -sha256 -dates
  read -r -p "Отпечаток сверен с независимым источником? [yes/no] " answer
  [[ $answer == yes ]] || die "Остановлено до изменения конфигурации"
  ca='' pin=yes
fi
python3 - "$tmp" "$host" "$ip" "$domain" "$base" "$ca" "$pin" <<'PY'
from pathlib import Path
import sys, re
tmp, host, ip, domain, base, ca, pin = sys.argv[1:]
out = Path(tmp)
values = dict(EVADE_AD_HOST=host, EVADE_AD_IP=ip, EVADE_AD_DOMAIN=domain,
              EVADE_AD_BASE=base, EVADE_AD_CA=ca, EVADE_COOKIE_SECURE="true")
env = Path(".env").read_text()
for key, value in values.items():
    pattern = rf"(?m)^[ \t]*(?:export[ \t]+)?{key}[ \t]*=.*$"
    line = f"{key}={value}"
    env, n = re.subn(pattern, line, env)
    if not n:
        env = env.rstrip("\n") + "\n" + line + "\n"
(out / ".env").write_text(env)
name = "docker-compose.override.yml"
s = Path(name).read_text()
s = re.sub(r"(?m)^.* # evade-ad-managed\n", "", s)
def insert(section, line):
    global s
    title = f"    {section}:\n"
    api = re.search(r"(?ms)^  api:\n.*?(?=^  \S|\Z)", s)
    if not api or api.group().count(title) != 1:
        raise SystemExit(f"Ожидалась одна секция {section} в override")
    s = s[:api.start()] + api.group().replace(title, title + "      " + line + " # evade-ad-managed\n") + s[api.end():]
if host in s or "EVADE_AD_CERT:" in s or "/run/evade/dc.pem" in s:
    raise SystemExit("В override уже есть ручные настройки контроллера. Проверь их.")
insert("extra_hosts", f'- "{host}:{ip}"')
if pin == "yes":
    insert("volumes", "- ./dc.pem:/run/evade/dc.pem:ro")
    insert("environment", "EVADE_AD_CERT: /run/evade/dc.pem")
(out / name).write_text(s)
PY
docker compose --env-file "$tmp/.env" -f docker-compose.yml -f "$tmp/docker-compose.override.yml" config -q
backup=$(mktemp -d "$HOME/evade-backup.XXXXXXXX")
cp .env docker-compose.override.yml "$backup/"
echo "Резервная копия: $backup"
mv "$tmp/.env" .env
mv "$tmp/docker-compose.override.yml" docker-compose.override.yml
"${compose[@]}" up -d --build --wait api web
"${compose[@]}" exec -T api python - <<'PY'
import os
from ldap3 import Server, Connection, NONE
from app.ad_tls import ad_tls
from app.accounts import domain
if not domain():
    raise SystemExit("AD не настроен")
server = Server(os.environ["EVADE_AD_HOST"], port=636, use_ssl=True, tls=ad_tls(),
                connect_timeout=6, get_info=NONE)
conn = Connection(server, auto_referrals=False)
conn.open(read_server_info=False)
print("LDAPS OK:", conn.socket.getpeername(), "UPN:", domain())
conn.unbind()
PY
echo "Открой EvaDE через HTTPS и выбери доменный вход."
