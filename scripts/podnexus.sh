#!/usr/bin/env bash
set -u
repo_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root" || exit 4
docker_command="${PODNEXUS_DOCKER:-docker}"
curl_command="${PODNEXUS_CURL:-curl}"
project_name="${PODNEXUS_PROJECT:-pod-final}"
command="${1:---help}"
if [ "$#" -gt 0 ]; then shift; fi
case "$command" in
  --help|-h|help)
    printf '%s\n' 'podnexus setup [--no-muse] | doctor [--live] [--json] | run --profile offline|pilot|daily [--detach] [--json] [--timeout N] | status [--run-id ID] [--json] | resume --run-id ID [--detach] [--json] | export --idea-id ID [--out PATH] | logs | stop'
    ;;
  doctor|run|status|resume|export)
    exec "$docker_command" compose -p "$project_name" exec -T api python -m app.cli "$command" "$@"
    ;;
  logs) exec "$docker_command" compose -p "$project_name" logs --tail 200 api worker ;;
  stop) exec "$docker_command" compose -p "$project_name" stop ;;
  setup)
    if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != '--no-muse' ]; }; then
      printf '%s\n' 'Tham so setup khong hop le.'; exit 4
    fi
    "$docker_command" info >/dev/null 2>&1 || { printf '%s\n' 'Docker chua chay. Hay khoi dong Docker va thu lai.'; exit 4; }
    if [ ! -f .env ]; then
      sed 's/^POSTGRES_HOST_PORT=.*/POSTGRES_HOST_PORT=55432/' .env.example > .env || exit 4
    fi
    if ! rg -q '^POSTGRES_HOST_PORT=' .env 2>/dev/null; then
      # grep is available on bootstrap hosts even when ripgrep is absent.
      if ! grep -q '^POSTGRES_HOST_PORT=' .env; then printf '\nPOSTGRES_HOST_PORT=55432\n' >> .env; fi
    fi
    mkdir -p data/secrets || exit 4
    if [ ! -f data/secrets/podnexus.env ]; then (umask 077; : > data/secrets/podnexus.env); fi
    chmod 600 data/secrets/podnexus.env || exit 4
    # Muse's supported desktop host is Windows. Other hosts must configure an
    # existing supported helper rather than launch an unsupported application.
    if [ "${1:-}" != '--no-muse' ]; then
      case "$(uname -s)" in
        MINGW*|MSYS*|CYGWIN*) powershell.exe -NoProfile -File scripts/start-muse.ps1 || exit $? ;;
        *) printf '%s\n' 'Muse can host Windows da dang nhap; cau hinh MUSE_HOST_URL hoac dung --no-muse.'; exit 4 ;;
      esac
    fi
    "$docker_command" compose -p "$project_name" up --build -d || exit $?
    env_value() { sed -n "s/^$1=//p" .env | tail -n 1 | tr -d '\r'; }
    api_port="${API_HOST_PORT:-$(env_value API_HOST_PORT)}"; api_port="${api_port:-8000}"
    ui_port="${FRONTEND_HOST_PORT:-$(env_value FRONTEND_HOST_PORT)}"; ui_port="${ui_port:-3000}"
    ui_url="${PUBLIC_UI_URL:-$(env_value PUBLIC_UI_URL)}"; ui_url="${ui_url:-http://localhost:$ui_port}"
    for url in "http://localhost:$api_port/api/v1/health" "$ui_url"; do
      ready=false
      for ((attempt=0; attempt<90; attempt++)); do
        if "$curl_command" --fail --silent --max-time 3 "$url" >/dev/null; then ready=true; break; fi
        sleep 2
      done
      if [ "$ready" != true ]; then printf '%s\n' "Qua thoi gian cho $url. Kiem tra podnexus logs."; exit 4; fi
    done
    "$docker_command" compose -p "$project_name" exec -T api python -m app.cli seed-offline || exit $?
    printf '%s\n' "San sang: $ui_url/setup"
    ;;
  *) printf '%s\n' 'Lenh khong hop le. Dung podnexus --help.'; exit 4 ;;
esac
