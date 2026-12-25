#!/usr/bin/env bash
# Check the public agent and its connection to the internal MCP app.
set -euo pipefail

agent_url=$(azd env get-value AGENT_URL)
health_url="${agent_url%/}/api/health"
python=python3
case "$OSTYPE" in
    msys*|cygwin*) python=python ;;
esac

curl --fail --silent --show-error "$health_url" | "$python" -c '
import json
import sys

health = json.load(sys.stdin)
tool_count = health.get("mcp_tool_count")
if not health.get("ready") or not tool_count:
    sys.exit("The agent is not ready or has no MCP tools.")
print(f"Agent is ready with {tool_count} MCP tools.")
'
