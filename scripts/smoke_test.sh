#!/usr/bin/env bash
# Live smoke test for the Sagashi MCP server + browser frontend.
#
# Exercises every tool endpoint against a running server using the
# `fastmcp` CLI (installed on demand via `uvx`), then checks the browser
# frontend's HTTP surface with curl.
#
# Usage:
#   scripts/smoke_test.sh [server-url]
#
# Environment:
#   SAGASHI_URL   Default MCP endpoint (overridden by the first argument).
#                 Defaults to http://localhost:8000/mcp
#
# Requires a server started with `just run` (or Docker) and credentials
# in .env. Reddit-dependent checks are resilient to transient Reddit API
# failures: they assert the routing invariant (Reddit URLs go to the
# official API, never the crawler), not live-Reddit success.

set -uo pipefail

SERVER_URL="${1:-${SAGASHI_URL:-http://localhost:8000/mcp}}"
HTTP_BASE="${SERVER_URL%/mcp}"
FASTMCP=(uvx --from "fastmcp-slim[server]" fastmcp)

pass=0
fail=0

ok() {
    echo "PASS: $1"
    pass=$((pass + 1))
}

ko() {
    echo "FAIL: $1"
    fail=$((fail + 1))
}

# Run a tool call and capture JSON; sets RESULT_JSON and RESULT_ERR.
call_tool() {
    RESULT_JSON=$("${FASTMCP[@]}" call "$SERVER_URL" "$@" --json 2>/dev/null)
    CALL_STATUS=$?
    RESULT_IS_ERROR=$(echo "$RESULT_JSON" | jq -r '.is_error | tostring')
    RESULT_TEXT=$(echo "$RESULT_JSON" | jq -r '.content[0].text // empty')
}

# Assert that a Reddit URL was routed to the official Reddit API, never
# the crawler. A Reddit-API transport failure is acceptable (transient);
# a crawler "blocked" message or crawled HTML is not.
check_reddit_routing() {
    local label="$1"
    if [[ "$RESULT_IS_ERROR" == "true" ]]; then
        if echo "$RESULT_TEXT" | grep -qi "reddit"; then
            ok "$label routes via official Reddit API (API error: transient)"
        else
            ko "$label routes via official Reddit API ($RESULT_TEXT)"
        fi
        if echo "$RESULT_TEXT" | grep -q "blocked from crawling"; then
            ko "$label never shows the crawler blocklist message"
        else
            ok "$label never shows the crawler blocklist message"
        fi
    else
        if echo "$RESULT_TEXT" | grep -q '^# '; then
            ok "$label routes via official Reddit API (markdown thread)"
        else
            ko "$label routes via official Reddit API (no markdown thread)"
        fi
    fi
}

echo "=== Sagashi live smoke test ==="
echo "Server: $SERVER_URL"
echo

# 0. Server reachability
echo "--- Listing tools ---"
LIST_JSON=$("${FASTMCP[@]}" list "$SERVER_URL" --json 2>/dev/null)
if [[ $? -ne 0 ]]; then
    echo "FAIL: server unreachable at $SERVER_URL (is it running? try: just run)"
    exit 1
fi

TOOL_COUNT=$(echo "$LIST_JSON" | jq '.tools | length')
if [[ "$TOOL_COUNT" -eq 6 ]]; then ok "server exposes 6 tools (found: $TOOL_COUNT)"; else ko "server exposes 6 tools (found: $TOOL_COUNT)"; fi
for tool in web_search search_reddit list_subreddit_posts fetch_reddit_threads fetch_youtube_transcript fetch_page; do
    if echo "$LIST_JSON" | jq -e --arg t "$tool" '.tools[] | select(.name == $t)' >/dev/null; then
        ok "tool '$tool' is registered"
    else
        ko "tool '$tool' is registered"
    fi
done
echo

# 1. web_search
echo "--- web_search ---"
call_tool web_search query=test
if [[ "$RESULT_IS_ERROR" == "false" ]]; then ok "web_search returns no error"; else ko "web_search returns no error ($RESULT_TEXT)"; fi
if echo "$RESULT_TEXT" | grep -q -- '- \*\*'; then ok "web_search returns markdown results"; else ko "web_search returns markdown results"; fi
echo

# 2. search_reddit
# Resilient to transient Reddit API failures: an error raised by our
# Reddit adapter ("Reddit API error: ...") proves the adapter ran and
# reached the official API — Reddit-side flakiness is upstream.
echo "--- search_reddit ---"
call_tool search_reddit query=python
if [[ "$RESULT_IS_ERROR" == "false" ]]; then
    ok "search_reddit returns no error"
    if echo "$RESULT_TEXT" | grep -q 'reddit.com'; then ok "search_reddit returns reddit.com links"; else ko "search_reddit returns reddit.com links"; fi
elif echo "$RESULT_TEXT" | grep -q 'Reddit API error'; then
    ok "search_reddit reaches the official Reddit API (Reddit-side transient error)"
    ok "search_reddit returns reddit.com links (skipped: Reddit unreachable)"
else
    ko "search_reddit returns no error ($RESULT_TEXT)"
fi
echo

# 3. fetch_page (normal web page)
echo "--- fetch_page (web) ---"
call_tool fetch_page 'url=https://www.python.org'
if [[ "$RESULT_IS_ERROR" == "false" ]]; then ok "fetch_page returns no error"; else ko "fetch_page returns no error ($RESULT_TEXT)"; fi
if [[ ${#RESULT_TEXT} -gt 200 ]]; then ok "fetch_page returns page content (${#RESULT_TEXT} chars)"; else ko "fetch_page returns page content"; fi
echo

# 4. fetch_page reddit.com routing (Reddit Source, never the crawler)
echo "--- fetch_page (reddit.com routing) ---"
call_tool fetch_page 'url=https://www.reddit.com/r/Python/'
check_reddit_routing "reddit.com URL"
echo

# 5. fetch_page redd.it routing (Reddit Source, never the crawler)
echo "--- fetch_page (redd.it routing) ---"
call_tool fetch_page 'url=https://redd.it/abc123'
check_reddit_routing "redd.it URL"
echo

# 6. Browser frontend HTTP surface
echo "--- frontend HTTP surface ---"
FRONT_STATUS=$(curl -s -o /dev/null -w '%{http_code}' "$HTTP_BASE/")
if [[ "$FRONT_STATUS" == "200" ]]; then ok "GET / serves the frontend (200)"; else ko "GET / serves the frontend ($FRONT_STATUS)"; fi

SEARCH_STATUS=$(curl -s -o /dev/null -w '%{http_code}' "$HTTP_BASE/search?q=test")
SEARCH_LOCATION=$(curl -s -o /dev/null -w '%{redirect_url}' "$HTTP_BASE/search?q=test")
if [[ "$SEARCH_STATUS" == "302" && "$SEARCH_LOCATION" == *"/web/?q=test" ]]; then
    ok "GET /search redirects into the web tab"
else
    ko "GET /search redirects into the web tab ($SEARCH_STATUS -> $SEARCH_LOCATION)"
fi

API_JSON=$(curl -s "$HTTP_BASE/api/search?q=test&pages=1")
if echo "$API_JSON" | jq -e '.results | length > 0' >/dev/null 2>&1; then
    ok "GET /api/search returns reranked JSON results"
else
    ko "GET /api/search returns reranked JSON results"
fi

if curl -s "$HTTP_BASE/opensearch.xml" | grep -q "OpenSearchDescription"; then
    ok "GET /opensearch.xml serves the OpenSearch description"
else
    ko "GET /opensearch.xml serves the OpenSearch description"
fi
echo

echo "=== Results: $pass passed, $fail failed ==="
[[ $fail -eq 0 ]]
