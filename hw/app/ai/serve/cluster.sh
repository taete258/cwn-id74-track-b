#!/usr/bin/env bash
# Local 2-GPU vLLM serving controller. API keys are sourced from an external file.
set -Eeuo pipefail

HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd -- "$HERE/../.." && pwd)
HOME_DIR=${HOME:?HOME must be set}
RESULTS=${VOC_RESULTS_DIR:-$HOME_DIR/hw/results/serving}
RUNTIME=${VOC_RUNTIME_DIR:-$HOME_DIR/hw/runtime/voc}
KEY_FILE=${VOC_API_KEY_FILE:-$HOME_DIR/.config/voc/ai_api_key}
NGINX_KEY_INCLUDE=${VOC_NGINX_KEY_INCLUDE:-/etc/nginx/ai_key.conf}
MODEL=${VOC_MODEL:-Qwen/Qwen3-4B-Instruct-2507}
ADAPTER=${VOC_ADAPTER:-$HOME_DIR/hw/results/train/adapter}
HOST=127.0.0.1

mkdir -p "$RESULTS" "$RUNTIME"
chmod 700 "$RUNTIME"

die() { echo "cluster.sh: $*" >&2; exit 1; }
need_key() {
  [[ -s "$KEY_FILE" ]] || die "missing API key file: $KEY_FILE (create it outside the repository, mode 600)"
  [[ $(stat -c '%a' "$KEY_FILE" 2>/dev/null || stat -f '%Lp' "$KEY_FILE") == 600 ]] || die "API key file must have mode 600"
}
prepare_nginx_key() {
  need_key
  local key; key=$(<"$KEY_FILE")
  [[ "$key" != *$'\n'* && "$key" != *'"'* && "$key" != *'\'* ]] || die "API key contains characters that cannot be safely placed in NGINX map"
  install -d -m 700 "$(dirname "$NGINX_KEY_INCLUDE")"
  (umask 077; printf '"Bearer %s" 1;\n' "$key" > "$NGINX_KEY_INCLUDE")
  chmod 600 "$NGINX_KEY_INCLUDE"
  unset key
}

pidfile() { printf '%s/%s.pid' "$RUNTIME" "$1"; }
stop_pid() {
  local name=$1 pidfile pid
  pidfile=$(pidfile "$name")
  [[ -s "$pidfile" ]] || return 0
  pid=$(<"$pidfile")
  if kill -0 "$pid" 2>/dev/null; then
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    for _ in {1..30}; do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    kill -KILL -- "-$pid" 2>/dev/null || true
  fi
  rm -f "$pidfile"
}
start_bg() {
  local name=$1; shift
  stop_pid "$name"
  setsid "$@" >"$RESULTS/$name.log" 2>&1 < /dev/null &
  echo "$!" >"$(pidfile "$name")"
}

verify_gpu1_clear() {
  command -v nvidia-smi >/dev/null || { [[ ${FAKE_MODE:-0} == 1 ]] && return 0; die "nvidia-smi required to verify GPU 1 shutdown"; }
  local gpu_uuid app_rows
  gpu_uuid=$(nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits | awk -F', *' '$1 == 1 {print $2}')
  [[ -n "$gpu_uuid" ]] || die "GPU index 1 not found"
  app_rows=$(nvidia-smi --query-compute-apps=gpu_uuid,pid,process_name --format=csv,noheader 2>/dev/null || true)
  if awk -F', *' -v uuid="$gpu_uuid" 'tolower($1)==tolower(uuid) && $3 ~ /VLLM::EngineCore/ {found=1} END {exit !found}' <<<"$app_rows"; then
    die "VLLM::EngineCore still uses GPU 1 ($gpu_uuid)"
  fi
  echo "GPU 1 clear: no VLLM::EngineCore process on $gpu_uuid"
}

nginx_start_or_reload() {
  local config=$1
  [[ -f "$config" ]] || die "missing NGINX config: $config"
  prepare_nginx_key
  sed "s|^pid /run/nginx.pid;|pid $RUNTIME/nginx.pid;|" "$config" > "$RUNTIME/nginx.conf"
  chmod 0644 "$RUNTIME/nginx.conf"
  if ! command -v nginx >/dev/null; then die "nginx executable not found"; fi
  nginx -t -c "$RUNTIME/nginx.conf" || die "nginx -t failed"
  if [[ -s "$RUNTIME/nginx.pid" ]] && kill -0 "$(<"$RUNTIME/nginx.pid")" 2>/dev/null; then
    nginx -c "$RUNTIME/nginx.conf" -s reload
  else
    nginx -c "$RUNTIME/nginx.conf"
  fi
}

wait_health() {
  local port=$1 tries=${2:-1200}
  for ((i=0; i<tries; i++)); do
    if curl --silent --fail --max-time 2 "http://127.0.0.1:$port/health" >/dev/null; then return 0; fi
    local pid; pid=$(<"$(pidfile "replica-$port")" 2>/dev/null || echo '')
    [[ -z "$pid" ]] || kill -0 "$pid" 2>/dev/null || die "replica on $port exited; see $RESULTS/replica-$port.log"
    sleep 1
  done
  die "timed out waiting for direct upstream health on $port"
}

start_fake() {
  local port=$1
  start_bg "replica-$port" python3 "$HERE/fake_vllm.py" --host "$HOST" --port "$port"
  wait_health "$port" 30
}

start_vllm() {
  local gpu=$1 port=$2 seqs=$3
  [[ -d "$ADAPTER" ]] || die "LoRA adapter directory not found: $ADAPTER"
  local -a args=(serve "$MODEL" --served-model-name "$MODEL" --host "$HOST" --port "$port"
    --gpu-memory-utilization 0.90 --max-num-seqs "$seqs" --max-model-len 4096 --enable-lora --max-lora-rank 16
    --lora-modules "voc=$ADAPTER")
  start_bg "replica-$port" env CUDA_VISIBLE_DEVICES="$gpu" vllm "${args[@]}"
  wait_health "$port"
}

stop_group_gpu1() {
  FAKE_MODE=0; [[ -f "$RUNTIME/fake_mode" ]] && FAKE_MODE=1
  stop_pid replica-8002
  verify_gpu1_clear
}

case "${1:-}" in
  up)
    mode=${2:-}; [[ "$mode" == c1 || "$mode" == c2 || "$mode" == c3 ]] || die "usage: cluster.sh up c1|c2|c3 [--fake]"
    shift 2
    fake=0
    while (($#)); do case "$1" in --fake) fake=1;; *) die "unknown option: $1";; esac; shift; done
    stop_pid replica-8001; stop_pid replica-8002
    rm -f "$RUNTIME/fake_mode"
    if ((fake)); then
      if [[ ! -s "$KEY_FILE" ]]; then
        command -v openssl >/dev/null || die "openssl required to create an external fake-mode key"
        KEY_FILE="$RUNTIME/fake_api_key"
        if [[ ! -s "$KEY_FILE" ]]; then (umask 077; openssl rand -hex 32 > "$KEY_FILE"); fi
        chmod 600 "$KEY_FILE"
      fi
      touch "$RUNTIME/fake_mode"
      start_fake 8001
      [[ "$mode" == c3 ]] && start_fake 8002
    else
      command -v vllm >/dev/null || die "vllm executable not found"
      [[ "$mode" == c1 ]] && seqs=1 || seqs=256
      start_vllm 0 8001 "$seqs"
      [[ "$mode" == c3 ]] && start_vllm 1 8002 256
    fi
    nginx_config="$HERE/nginx.conf"
    [[ "$mode" == c1 ]] && nginx_config="$HERE/nginx_c1.conf"
    [[ "$mode" == c2 ]] && nginx_config="$HERE/nginx_c2.conf"
    nginx_start_or_reload "$nginx_config"
    echo "Serving ready: mode=$mode fake=$fake; direct upstream health passed; NGINX reloaded without truncating access log."
    ;;
  stop-gpu1|down-gpu1)
    stop_group_gpu1
    ;;
  status)
    for port in 8001 8002; do
      code=$(curl -sS -o /dev/null --max-time 2 -w '%{http_code}' "http://127.0.0.1:$port/health" 2>/dev/null || true)
      printf 'upstream 127.0.0.1:%s health=%s\n' "$port" "${code:-000}"
    done
    pgrep -a -x nginx || true
    ;;
  down)
    FAKE_MODE=0; [[ -f "$RUNTIME/fake_mode" ]] && FAKE_MODE=1
    stop_pid replica-8001; stop_pid replica-8002
    if [[ -s "$RUNTIME/nginx.pid" ]] && kill -0 "$(<"$RUNTIME/nginx.pid")" 2>/dev/null; then nginx -c "$RUNTIME/nginx.conf" -s quit || true; fi
    rm -f "$RUNTIME/fake_mode"
    ((FAKE_MODE)) || verify_gpu1_clear
    echo "Serving stopped."
    ;;
  nginx-reload)
    config=${2:-$HERE/nginx.conf}
    nginx_start_or_reload "$config"
    ;;
  *)
    echo "Usage: $0 up c1|c2|c3 [--fake] | stop-gpu1 | status | nginx-reload [config] | down" >&2
    exit 2
    ;;
esac
