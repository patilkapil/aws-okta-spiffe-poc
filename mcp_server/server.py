"""Tiny demo MCP server (static, silly data) protected by an Okta access token.

Run:  uvicorn server:app --port 8787
Needs a .env next to this file (see .env.example).
"""
import os
import random
from pathlib import Path

import jwt  # PyJWT
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

load_dotenv(Path(__file__).resolve().parent / ".env")

ISSUER = os.environ["OKTA_ISSUER"]            # https://yourorg.okta.com/oauth2/<auth-server-id>
AUDIENCE = os.environ["MCP_AUDIENCE"]         # api://mcp-demo
REQUIRED_SCOPE = os.environ.get("REQUIRED_SCOPE", "mcp:tools")

jwks = jwt.PyJWKClient(f"{ISSUER}/v1/keys")   # fetches + caches Okta's signing keys
app = FastAPI()

# ---- Static, silly data -----------------------------------------------------
JOKES = [
    "Why did the AI agent get promoted? Excellent token management.",
    "I told my agent a secret. It stored it in plaintext. We no longer speak.",
    "A SPIFFE ID walks into a bar. The bartender says: 'Prove it.'",
    "There are 10 kinds of agents: those who rotate credentials, and those who got breached.",
]
EXCUSES = [
    "The LLM hallucinated my homework.",
    "Okta deactivated me. It's not me, it's policy.",
    "My JWT expired, and so did my motivation.",
    "Production was fine. This is a demo. Everything is fine.",
]

TOOLS = [
    {"name": "tell_joke", "description": "Returns a questionable security joke.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_excuse", "description": "Returns an excuse for why the agent failed.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "whoami", "description": "Returns the claims of the Okta token this server received.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def run_tool(name: str, claims: dict) -> str:
    if name == "tell_joke":
        return random.choice(JOKES)
    if name == "get_excuse":
        return random.choice(EXCUSES)
    if name == "whoami":
        return "\n".join(f"{k}: {v}" for k, v in claims.items())
    raise HTTPException(400, f"Unknown tool {name}")


# ---- Okta token check -------------------------------------------------------
def check_token(request: Request) -> dict:
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "Missing bearer token")
    try:
        key = jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=ISSUER, audience=AUDIENCE)
    except Exception as e:
        raise HTTPException(401, f"Invalid token: {e}")
    if REQUIRED_SCOPE not in claims.get("scp", []):
        raise HTTPException(401, f"Missing scope {REQUIRED_SCOPE}")
    return claims


# ---- Minimal MCP (JSON-RPC over HTTP POST) ----------------------------------
@app.get("/.well-known/oauth-protected-resource")
@app.get("/.well-known/oauth-protected-resource/mcp")  # path-suffixed form used when the resource URL ends in /mcp
def resource_metadata():
    """Tells MCP clients which authorization server protects this server."""
    return {"resource": AUDIENCE, "authorization_servers": [ISSUER], "scopes_supported": [REQUIRED_SCOPE]}


@app.post("/mcp")
async def mcp(request: Request):
    claims = check_token(request)
    print("Accepted token for sub:", claims.get("sub"))
    msg = await request.json()
    method, id_ = msg.get("method"), msg.get("id")

    if method == "initialize":
        result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "silly-demo-mcp", "version": "0.1.0"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": run_tool(msg["params"]["name"], claims)}]}
    elif method == "ping":
        result = {}
    else:  # notifications such as notifications/initialized need no reply body
        return Response(status_code=202)

    return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": result})
