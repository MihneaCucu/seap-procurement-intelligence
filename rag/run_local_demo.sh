#!/usr/bin/env bash
# Launch the prepared SEAP model for one demo question and clean up our server.
set -euo pipefail

repo_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo_dir"
port=${SEAP_OLLAMA_PORT:-11438}
models=${SEAP_OLLAMA_MODELS:-"$repo_dir/../seap-local-models"}
model=${SEAP_OLLAMA_MODEL:-seap-gemma4:e4b-it-q4_K_M}
question=${1:-'Care a avut prețul mai mic pe top și ce explică diferența dintre totaluri?'}
if (( $# > 1 )); then
    printf 'Utilizare: bash rag/run_local_demo.sh ["întrebare"]\n' >&2
    exit 2
fi
if [[ ! "$port" =~ ^[0-9]{1,5}$ ]] || (( 10#$port < 1024 || 10#$port > 65535 )); then
    printf 'SEAP_OLLAMA_PORT trebuie să fie între 1024 și 65535.\n' >&2
    exit 2
fi
port=$((10#$port))

server_pid=
server_log=
cleanup() {
    if [[ -n "$server_pid" ]]; then
        kill "$server_pid" 2>/dev/null || true
        wait "$server_pid" 2>/dev/null || true
    fi
    if [[ -n "$server_log" ]]; then
        rm -f -- "$server_log"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

server_ready() {
    curl --noproxy '*' -fsS --max-time 1 "http://127.0.0.1:$port/api/version" >/dev/null 2>&1
}

if ! server_ready; then
    ollama=$(command -v ollama || true)
    if [[ -z "$ollama" && -x /Applications/Ollama.app/Contents/Resources/ollama ]]; then
        ollama=/Applications/Ollama.app/Contents/Resources/ollama
    fi
    if [[ -n "$ollama" && -d "$models/blobs" ]]; then
        server_log=$(mktemp "${TMPDIR:-/tmp}/seap-ollama-demo.XXXXXX")
        OLLAMA_NO_CLOUD=1 LLAMA_ARG_DEVICE=none OLLAMA_MODELS="$models" OLLAMA_HOST="127.0.0.1:$port" \
            "$ollama" serve >"$server_log" 2>&1 &
        server_pid=$!
        for ((attempt=0; attempt<20; attempt++)); do
            if server_ready || ! kill -0 "$server_pid" 2>/dev/null; then
                break
            fi
            sleep 0.25
        done
    fi
fi

if ! server_ready; then
    printf 'Ollama indisponibil pe portul %s. Se afișează răspunsul calculat local.\n' "$port" >&2
fi
python3 -m rag --demo --ollama="$model" --ollama-port "$port" --ollama-cpu -- "$question"
