"""AgentCore agent (DEMO): SPIFFE identity -> Okta Cross App Access -> MCP server.

Every Okta call is authenticated with a fresh SPIFFE JWT-SVID from AWS, so the agent stores no secret.
The caller's Okta token arrives in the Authorization header (AgentCore validates it first).
"""
import base64
import json

# Import bedrock_agentcore before boto3 creates a client, so the agent's own identity is used
from bedrock_agentcore import BedrockAgentCoreApp

import boto3
import httpx
from mcp.client.streamable_http import streamablehttp_client
from starlette.responses import JSONResponse
from starlette.routing import Route
from strands import Agent
from strands.tools.mcp import MCPClient

app = BedrockAgentCoreApp()
agent = Agent(model="global.anthropic.claude-haiku-4-5-20251001-v1:0")

# ---- Static demo values ------------------------------------------------------
# TODO: replace the four values below with your own configuration (Okta org, authorization server,
#       the agent's Okta client ID, and your MCP server URL). These are the author's demo values.
# TODO: Use Secrets Manager for the dependent variables
ORG = "https://<your-org>.okta.com"                        # Okta org authorization server
MCP_AS = f"{ORG}/oauth2/<auth-server-id>"                  # custom authorization server protecting the MCP server
CLIENT_ID = "<agent-okta-client-id>"                       # this agent's Okta client ID
MCP_URL = "https://<your-mcp-domain>/mcp"                  # MCP Server URL
SCOPE = "mcp:tools"

steps = []


def log(msg):
    print(msg, flush=True)      # shows in CloudWatch
    steps.append(msg)           # and is returned to the caller


def claims(token):
    """Decode a JWT payload for display (no verification)."""
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def show(label, token):
    """Log the decoded claims of a token (never the raw token, it is a credential)."""
    log(f"    {label} claims: {json.dumps(claims(token), indent=2)}")


def svid(audience):
    """Ask AWS STS for the agent's SPIFFE JWT-SVID. It is signed by AWS and names the agent as `sub`."""
    sts = boto3.client("sts", region_name="us-east-1")
    return sts.get_web_identity_token(
        Audience=[audience], SigningAlgorithm="RS256", TokenType="JWT_SVID"
    )["WebIdentityToken"]


def okta(url, audience, form):
    """Call an Okta token endpoint, authenticating as the agent with a SPIFFE JWT-SVID (no client secret)."""
    form["client_id"] = CLIENT_ID
    form["client_assertion_type"] = "urn:ietf:params:oauth:client-assertion-type:jwt-spiffe"
    form["client_assertion"] = svid(audience)       # `audience` = the Okta server receiving this call
    show(f"SPIFFE JWT-SVID (aud={audience})", form["client_assertion"])
    resp = httpx.post(url, data=form, timeout=20)
    if resp.status_code != 200:
        raise RuntimeError(f"Okta said HTTP {resp.status_code}: {resp.text}")
    return resp.json()


# TODO: Needs to be explained: whether AWS IAM Credential Broker + AgentCore Gateway can replace these token exchanges.
def get_mcp_token(p):
    log(f"[0] agent identity (SPIFFE ID from AWS): {claims(svid(ORG))['sub']}")

    # 1. Who is the agent acting for? The signed-in user, via the access token the web app sent.
    subject = p["caller_token"]
    log(f"[1] caller: {claims(subject).get('sub')}")
    show("caller access token", subject)

    # 2. That token -> ID-JAG (Okta's "this agent may act for this subject" assertion)
    id_jag = okta(f"{ORG}/oauth2/v1/token", ORG, {
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
        "requested_token_type": "urn:ietf:params:oauth:token-type:id-jag",
        "subject_token": subject, "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": MCP_AS, "resource": MCP_URL, "scope": SCOPE,
    })["access_token"]
    log("[2] Okta issued an ID-JAG")
    show("ID-JAG", id_jag)

    # 3. The ID-JAG -> access token for the MCP server
    token = okta(f"{MCP_AS}/v1/token", MCP_AS, {
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": id_jag, "scope": SCOPE,
    })["access_token"]
    c = claims(token)
    log(f"[3] MCP token: user={c.get('sub')} agent={(c.get('act') or {}).get('sub')} scope={c.get('scp')}")
    show("MCP access token", token)
    return token


@app.entrypoint
def invoke(payload, context):
    # The caller's Okta token arrives as "Authorization: Bearer ..." (AgentCore already validated it)
    auth = {k.lower(): v for k, v in (context.request_headers or {}).items()}.get("authorization", "")
    if auth.startswith("Bearer "):
        payload["caller_token"] = auth[len("Bearer "):]
    steps.clear()
    try:
        token = get_mcp_token(payload)
        mcp = MCPClient(lambda: streamablehttp_client(MCP_URL, headers={"Authorization": f"Bearer {token}"}))
        with mcp:                                   # the model chooses which MCP tools to call
            tools = mcp.list_tools_sync()
            prompt = payload.get("prompt") or "Tell me a joke, then tell me which user and agent are behind this request."
            log(f"[4] model answer: {Agent(model=agent.model, tools=tools)(prompt)}")
    except Exception as e:
        log(f"FAILED: {e}")
    return {"log": steps}


async def warmup(request):
    """V2 build/validate warmup hook; load what sessions need here"""
    return JSONResponse({"status": "warm"})

app.router.routes.append(Route("/warmup", warmup, methods=["POST"]))

if __name__ == "__main__":
    app.run()
