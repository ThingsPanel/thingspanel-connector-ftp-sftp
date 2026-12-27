#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
test "${GITHUB_EVENT_NAME:-}" = push || test "${GITHUB_EVENT_NAME:-}" = workflow_dispatch
test "${GITHUB_REPOSITORY:-}" = ThingsPanel/thingspanel-connector-ftp-sftp
test -n "${RUNNER_TEMP:-}"
test -z "$(docker ps -aq)" || { echo 'Refusing runner with existing Docker containers'; exit 1; }
repo="$PWD"
installer="$RUNNER_TEMP/installer-v1.4.10"
stack="$RUNNER_TEMP/tp-connector-stage-${GITHUB_RUN_ID}"
sandbox="$RUNNER_TEMP/tp-sftp-gate"
mkdir -p "$sandbox/fixtures" "$sandbox/archives" evidence
chmod 700 "$sandbox"
trap 'rc=$?; rm -f "$repo/ci/third-party-licenses/.tmp" || true; if test "$rc" -ne 0 && test -n "${COMPOSE_PROJECT_NAME:-}"; then bash ci/diagnose.sh; fi; exit "$rc"' EXIT
git clone --filter=blob:none --branch v1.4.10 --depth=1 https://github.com/ThingsPanel/thingspanel-installer.git "$installer"
test "$(git -C "$installer" rev-parse HEAD)" = a2c8b50b8caea78b704056494ee2a0445151c03b
go test -count=1 ./...
# Include all dependency licenses from module cache in the production-format archive.
mkdir -p ci/third-party-licenses
go list -m -f '{{if .Dir}}{{.Path}}|{{.Dir}}{{end}}' all | while IFS='|' read -r name path; do
  test -n "$path" || continue
  mkdir -p "ci/third-party-licenses/$name"
  for f in "$path"/LICENSE* "$path"/NOTICE* "$path"/COPYING*; do
    test -f "$f" || continue; cp "$f" "ci/third-party-licenses/$name/"
  done
done
for arch in amd64 arm64; do
  CGO_ENABLED=0 GOOS=linux GOARCH="$arch" go build -trimpath -buildvcs=false -ldflags="-s -w" -o "$sandbox/app-$arch" .
  python3 ci/pack.py "$arch" "$sandbox/app-$arch" /etc/ssl/certs/ca-certificates.crt "$sandbox/archives/ftp-sftp-image-linux-$arch.tar" "$repo"
done
PYTHONPATH="$installer/tools" python3 - "$sandbox/archives" <<'PY' > evidence/dual-arch-check.json
import sys,json
from pathlib import Path
from build_connector_catalog import image_metadata
path=Path(sys.argv[1]);print(json.dumps({a:image_metadata(path/f'ftp-sftp-image-linux-{a}.tar',a,'ftp-sftp') for a in ('amd64','arm64')},indent=2))
PY
# Read exact frozen installer source; direct update avoids host installer changing unrelated paths.
# Its plugin bundle download is deliberately the official signed current baseline; expected-version rejects mismatches.
# Standard Github runner is brand new and stack is under RUNNER_TEMP.
export COMPOSE_PROJECT_NAME="tp-sftp-gate-${GITHUB_RUN_ID}"
mkdir -p "$stack"
sudo --preserve-env=COMPOSE_PROJECT_NAME,RUNNER_ENVIRONMENT python3 ci/install_diagnostic.py "$installer/config/native/update.py" --root "$stack" --base-url https://raw.githubusercontent.com/ThingsPanel/thingspanel-installer/a2c8b50b8caea78b704056494ee2a0445151c03b --expected-version v1.4.10
test "$(cat "$installer/VERSION")" = v1.4.10
sudo --preserve-env=COMPOSE_PROJECT_NAME docker compose --project-directory "$stack" ps > evidence/platform-compose-ps.txt
# Determine engine storage from the same native activation path in the official updater.
sudo python3 - "$installer" "$stack" <<'PY' > "$sandbox/storage"
import json, pathlib, sys
sys.path.insert(0,sys.argv[1]+"/config/native")
import update
b=update.active_plugin_directory(pathlib.Path(sys.argv[2]))
assert b is not None
cat=json.loads((b/'plugins/plugin-catalog.json').read_text())
print(cat.get('image_store','classic'))
PY
store="$(cat "$sandbox/storage")"
test "$store" = classic || test "$store" = containerd
sudo python3 ci/prepare_candidate.py "$installer" "$stack" "$sandbox/archives/ftp-sftp-image-linux-amd64.tar" "$sandbox/candidate" "$store" > "$sandbox/candidate.json"
bundle="$(jq -r '.bundle' "$sandbox/candidate.json")"
local_catalog="$(jq -r '.catalog' "$sandbox/candidate.json")"
local_root="$(jq -r '.root' "$sandbox/candidate.json")"
image_id="$(jq -r '.image_id' "$sandbox/candidate.json")"
docker load -i "$sandbox/archives/ftp-sftp-image-linux-amd64.tar"
test "$(docker image inspect --format '{{.Id}}' "$image_id")" = "$image_id"
agent_image="$(sudo --preserve-env=COMPOSE_PROJECT_NAME docker compose --project-directory "$stack" config --format json | jq -r '.services.backend.image')"
# Restart only the disposable test Agent with local ephemeral trust. Preserve original production pointer.
sudo --preserve-env=COMPOSE_PROJECT_NAME python3 "$bundle/tools/agent_host.py" up --stack-dir "$stack" --agent-dir "$stack/.tp-agent" --agent-bin "$bundle/bin/tp-agent" --catalog "$local_catalog" --trust-root "$local_root" --agent-image "$agent_image"
# Fixture gets only its own directory, read-only, and its own service network.
mkdir -p "$sandbox/fixtures"
printf 'device_id,temperature,state\nsynthetic-meter,22.4,on\n' > "$sandbox/fixtures/meters.csv"
chmod 755 "$sandbox" "$sandbox/fixtures";chmod 644 "$sandbox/fixtures/meters.csv"
CGO_ENABLED=0 go build -buildvcs=false -o "$sandbox/sftp-fixture" ./ci/fixture
docker run --rm -d --name "sftp-fixture-${GITHUB_RUN_ID}" --network "${COMPOSE_PROJECT_NAME}_thingspanel_network" --network-alias sftp-fixture --user 65534:65534 --read-only --mount "type=bind,src=$sandbox/sftp-fixture,dst=/app,readonly" --mount "type=bind,src=$sandbox/fixtures,dst=/fixtures,readonly" --entrypoint /app "$agent_image" /fixtures
fingerprint=''
for i in $(seq 1 20); do
  fingerprint="$(docker logs "sftp-fixture-${GITHUB_RUN_ID}" 2>&1 | grep '^SHA256:' | head -1 || true)"
  test -n "$fingerprint" && break
  sleep 1
done
test -n "$fingerprint"
python3 ci/platform_smoke.py "$sandbox/fixtures" "$fingerprint"
cp platform-smoke-result.json evidence/
