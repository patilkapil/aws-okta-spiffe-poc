# SPIFFE agent identity: AWS AgentCore + Okta + MCP

Use case: an AI agent running on AWS acts on behalf of a signed-in user to call business tools, and security can prove which agent did what for whom, using a short-lived AWS-issued identity instead of a stored secret.

- AWS gives the agent a SPIFFE ID, delivered as a JWT-SVID. The agent stores no secret.
- Okta accepts the JWT-SVID and issues a token with the scope `mcp:tools`.
- The MCP server accepts only Okta tokens.

AWS answers "who is this agent?". Okta answers "may it use this resource, and with what scope?".

## Flow

1. The user signs in to the web app (`web_app.py`) at Okta. The web app gets an access token (`aud` = the agent's resource URL, `scp` = `agent:invoke`).
2. The web app invokes the agent on AgentCore with `Authorization: Bearer <that token>`. AgentCore validates the token (issuer, audience, scope and the web app's client ID) before the agent runs. No AWS keys are involved.
3. The agent gets a JWT-SVID from AWS STS. It sends it to Okta as the client assertion, with the caller's token as `subject_token`. Okta returns an ID-JAG.
4. The agent gets a new JWT-SVID and exchanges the ID-JAG for an MCP access token.
5. The agent calls the MCP server with that token.

Final token: `sub` = the user, `act` = the agent (and the web app inside it), `aud` = the MCP URL, `scp` = `mcp:tools`.

## Requirements

- AWS account with Bedrock AgentCore and Claude model access
- Okta org with Okta for AI Agents (super admin)
- Python 3.12+, `uv`, ngrok

## 1. MCP server

```bash
cd mcp_server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

`mcp_server/.env`:
```
OKTA_ISSUER=https://<org>.okta.com/oauth2/<auth-server-id>
MCP_AUDIENCE=https://<ngrok-domain>/mcp
```

```bash
.venv/bin/uvicorn server:app --port 8787
ngrok http --url=https://<ngrok-domain> 8787
```

## 2. Okta

1. Custom authorization server: note the issuer and ID. Add scopes `mcp:tools` and `agent:invoke`.
2. Register the MCP server (URL `https://<ngrok-domain>/mcp`) using that authorization server.
3. Add a SPIFFE trust domain `<aws-account-id>.aws.internal`. The bundle URL must end in `/bundle`. It is not the JWKS URL.
4. Import the agent from AgentCore. Set its SPIFFE ID and use SPIFFE as client authentication. Note the client ID.
5. Connect the agent to the MCP server with the scope `mcp:tools`.
6. Enable Machine access on the agent with the same authorization server. Set a resource URL. Any unique URL works.
7. Create a web app (OIDC, Authorization Code) with a client secret and the sign-in redirect URI `http://localhost:8000/callback`. Link it to the agent. Add an access policy rule for Authorization Code with `agent:invoke`.

## 3. AWS

1. Create an AgentCore runtime on platform V2 with IAM for agents enabled. Placeholder code is fine.
2. Add an inline policy to the runtime role allowing `sts:GetWebIdentityToken`.
3. Note the runtime ID, ARN and the S3 bucket it uses.
4. The SPIFFE ID is `spiffe://<account>.aws.internal/<region>/bedrock-agentcore/runtime/<name>/<runtime-id>`. Enter it in Okta (2.4).

## 4. Configure

Change these hard-coded values to yours:

| File | Values |
|---|---|
| `agent.py` | `ORG`, `MCP_AS`, `CLIENT_ID`, `MCP_URL` |
| `deploy.py` | `RUNTIME_ID`, `BUCKET`, `REGION` |

Copy `.env.example` to `.env` and fill it in. `OKTA_AUTH_SERVER` is the full issuer, `https://<org>.okta.com/oauth2/<auth-server-id>`.

## 5. Run

```bash
pip install -r web_requirements.txt
python3 deploy.py
python3 web_app.py        # open http://localhost:8000, sign in, then "Send this token to the agent"
```

`deploy.py` also sets the inbound authorizer on the runtime. The page shows the agent's log: steps [0] to [4] and the claims of each token.

## Files

| File | Purpose |
|---|---|
| `agent.py` | The agent (deployed to AgentCore) |
| `deploy.py` | Updates an existing runtime with `agent.py` and the inbound authorizer. It does not create a runtime. |
| `web_app.py` | The caller: user sign-in, then invokes the agent with the user's Okta token |
| `mcp_server/` | MCP server |
| `flow.html` | Flow diagram with explanations (open in a browser) |
| `requirements.txt` | The agent's packages (go into the zip) |
| `web_requirements.txt` | The web app's packages |

## Troubleshooting

| Symptom | Cause |
|---|---|
| Old behaviour after deploy | A running session keeps the old code. The web app uses a new session ID on every call. |
| Token `sub` is a role ARN | Needs `TokenType="JWT_SVID"`, boto3 >= 1.44.22, and `bedrock_agentcore` imported before boto3 clients |
| `UPDATE_FAILED` | Check the runtime's CloudWatch logs. Keep `mcp<2` in `requirements.txt` |
| AgentCore 401/403 on invoke | The token's issuer, audience (`AGENT_RESOURCE_URL`), scope or client ID (`WEB_CLIENT_ID`) does not match the authorizer |
| `client_assertion_invalid_signature` | The bundle URL is the JWKS, not the SPIFFE bundle |
| `no delegation policy authorizes this token` | The web app is not linked to the agent in Okta |
| `invalid_target` | The exchange needs both `audience` and `resource` |

Each JWT-SVID has one audience and works once, so the agent gets a new one before each Okta call.

## Scope & Limitations

This PoC focuses strictly on one thing: **an AWS agent signing in to Okta using a SPIFFE identity (JWT-SVID) instead of a client secret.** The cross-app access (ID-JAG) and MCP steps are included just to show the flow working end to end.

A few intentional trade-offs to keep the handshake simple to inspect:

* **Agent holds the MCP token:** In production, you'd typically move token exchange to a gateway so the agent doesn't hold the bearer token in memory. Keeping it in the agent here makes the SPIFFE-to-Okta handshake easier to trace.

---
<sub>Built with help from Claude</sub>
