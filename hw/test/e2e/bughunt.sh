#!/usr/bin/env bash
# D5: same suite against BUG_MODE=1, without reading docs/BUGS-SECRET.md. Restores BUG_MODE=0 at the end.
set -euo pipefail
cd "$(dirname "$0")"
APP=../../app; OUT=../evidence/bughunt; P=${COMPOSE_PROJECT_NAME:?set COMPOSE_PROJECT_NAME}
mkdir -p "$OUT"
up() {
  (cd "$APP" && BUG_MODE=$1 docker compose --env-file .env.example -p "$P" up -d --force-recreate web >/dev/null 2>&1)
  for _ in $(seq 1 120); do curl -sf http://127.0.0.1:3430/api/health >/dev/null && return; sleep 2; done
  echo "web not healthy"; exit 1
}
up 1
docker exec "$P-web-1" sh -c 'echo BUG_MODE=$BUG_MODE' | tee "$OUT/bug-mode.txt"
[ -d videos ] && mv videos "videos-before-bughunt-$(date +%s)"
PW_JSON=$OUT/run-bug1.json npx playwright test > "$OUT/run-bug1.txt" 2>&1 || true
tail -4 "$OUT/run-bug1.txt"
FAILED=$(python3 -c "import json,sys;r=json.load(open(sys.argv[1]));t=[]
def w(s):
 [w(x) for x in s.get('suites',[])]
 [t.append(sp['title'].split()[0]) for sp in s.get('specs',[]) for x in sp['tests'] if x['results'][-1]['status']!='passed']
[w(s) for s in r['suites']];print(' '.join(t))" "$OUT/run-bug1.json")
echo "failed: $FAILED"
# GIF only for the TCs that caught something
GIF_OUT=$OUT/gif bash to-gif.sh $FAILED > "$OUT/gif-sizes.txt"
up 0
docker exec "$P-web-1" sh -c 'echo restored BUG_MODE=$BUG_MODE'
