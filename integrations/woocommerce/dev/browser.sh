#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
wp() { docker compose run --rm -T cli "$@"; }
product=$(wp option get sp_test_product)
for type in classic blocks; do
  page=$(wp option get "sp_test_$type")
  wp option update woocommerce_checkout_page_id "$page"
  node tests/browser.cjs http://127.0.0.1:18967 "$product" "$page" "$type"
done
