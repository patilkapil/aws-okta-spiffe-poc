# Demo MCP server (protected by Okta)

A tiny MCP server with static data. It only accepts a valid Okta access token (issuer, audience and the scope `mcp:tools`).

Tools: `tell_joke`, `get_excuse`, `whoami` (returns the claims of the token it received).

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

Create `.env` in this folder:
```
OKTA_ISSUER=https://<org>.okta.com/oauth2/<auth-server-id>
MCP_AUDIENCE=https://<ngrok-domain>/mcp
```

`MCP_AUDIENCE` must be the exact public URL of the server (no trailing slash). It must match the audience in Okta.

```bash
.venv/bin/uvicorn server:app --port 8787          # terminal 1
ngrok http --url=<ngrok-domain> 8787              # terminal 2
```

Check: a call without a token must return 401.
```bash
curl -i -X POST https://<ngrok-domain>/mcp -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

## Register it in Okta

The server must be running and reachable first, because Okta reads its metadata from the URL.

1. **Authorization server.** Security > API > Authorization Servers > Add.
   - Audience: `https://<ngrok-domain>/mcp`
   - Scope: `mcp:tools`
   - Note the Issuer URI. It is `OKTA_ISSUER`.
2. **MCP server.** Applications and Resources > MCP Servers > Add MCP server.
   - Name: `silly-demo-mcp`
   - Resource identifier: `https://<ngrok-domain>/mcp`
   - Authorization server: the one from step 1.
   - Access method: enable Cross App Access.
3. **Agent.** Directory > AI Agents > your agent > add a resource connection to `silly-demo-mcp`, limited to the scope `mcp:tools`.

The agent itself is set up in the root README (section 2).
