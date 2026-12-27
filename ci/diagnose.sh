#!/usr/bin/env bash
set +e
sudo docker ps -a --format '{{.Names}}|{{.Status}}' > evidence/platform-compose-ps.txt
cat evidence/platform-compose-ps.txt
agent="tp-agent-${COMPOSE_PROJECT_NAME}"
if sudo docker inspect --format '{{.State.Status}}|{{.State.ExitCode}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$agent" >/tmp/tp-agent-state; then
  printf 'Agent state: '; cat /tmp/tp-agent-state
fi
# Print only known fixed category labels, never actual log lines.
sudo docker logs --tail 80 "$agent" 2>&1 | python3 -c 'import re,sys; s=sys.stdin.read(); p={"docker-api":r"client version.*too old|minimum supported api version","permission":r"permission denied|operation not permitted","catalog":r"catalog.*(signature|invalid|expired|verif)|trust root","socket":r"socket|connect.*docker","exec-format":r"exec format", "state":r"state.*(error|fail|invalid)"}; print("Agent log categories:",",".join(k for k,v in p.items() if re.search(v,s,re.I)) or "unclassified")'
