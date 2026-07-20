#!/bin/sh
# Writes /usr/share/nginx/html/config.js at container start, using whatever
# API_BASE_URL was passed into the container's environment. index.html
# loads this BEFORE api.js, and api.js reads window.__DOCSCANNER_CONFIG__
# instead of a hardcoded constant.
set -e

cat > /usr/share/nginx/html/config.js <<EOF
window.__DOCSCANNER_CONFIG__ = {
  API_BASE_URL: "${API_BASE_URL:-/api/v1}"
};
EOF
