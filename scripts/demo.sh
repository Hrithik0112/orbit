#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."

# Use a dedicated project and volume. These settings never select the developer's regular stack.
export ORBIT_ENV_FILE=.env.example
export ORBIT_WEB_PORT=3100 ORBIT_API_PORT=8100 ORBIT_MAILPIT_PORT=8125
export WORKFLOW_CONVERSION_SECONDS=180

demo_compose() {
    docker compose --env-file .env.example -p orbit-demo "$@"
}

case "${1:-start}" in
    start)
        demo_compose up --build --wait --wait-timeout 180
        python3 scripts/seed_demo.py
        ;;
    seed)
        python3 scripts/seed_demo.py
        ;;
    stop)
        demo_compose down
        ;;
    reset)
        demo_compose down --volumes
        python3 scripts/seed_demo.py --forget
        ;;
    compose)
        shift
        demo_compose "$@"
        ;;
    *)
        printf '%s\n' 'Usage: ./scripts/demo.sh [start|seed|stop|reset]' >&2
        exit 2
        ;;
esac
