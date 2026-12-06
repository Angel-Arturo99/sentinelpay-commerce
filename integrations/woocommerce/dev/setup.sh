#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 tools/package.py
docker compose up -d --wait
for attempt in {1..60}; do
  if curl --max-time 3 -fsS http://127.0.0.1:18967/wp-admin/install.php >/dev/null; then break; fi
  sleep 2
done
wp() { docker compose run --rm -T cli "$@"; }
if ! wp core is-installed; then
  wp core install --url=http://127.0.0.1:18967 --title=SentinelLab --admin_user=demo --admin_password=local-lab-only --admin_email=demo@example.invalid --skip-email
fi
wp plugin install https://downloads.wordpress.org/plugin/woocommerce.10.4.3.zip --activate --force
wp plugin install /project/dist/sentinelpay-woocommerce.zip --activate --force
wp eval-file /project/tests/setup.php
