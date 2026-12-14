"""Step 1: tiny web app (the caller). Signs a user in at Okta and shows the access token claims.

Run:  python3 web_app.py      then open http://localhost:8000
Needs in .env: OKTA_AUTH_SERVER, WEB_CLIENT_ID, WEB_CLIENT_SECRET, AGENT_RESOURCE_URL, AGENT_ARN
"""
import os, json, secrets, urllib.parse
import httpx, jwt, uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse

load_dotenv()
AS = os.environ["OKTA_AUTH_SERVER"]   # custom authorization server
CLIENT_ID, CLIENT_SECRET = os.environ["WEB_CLIENT_ID"], os.environ["WEB_CLIENT_SECRET"]
RESOURCE = os.environ["AGENT_RESOURCE_URL"]
ARN = os.environ["AGENT_ARN"]
REDIRECT = "http://localhost:8000/callback"

app = FastAPI()
state = {}   # demo only: keeps the token in memory for the next step


@app.get("/", response_class=HTMLResponse)
def home():
    return '<h3>Web app (caller)</h3><a href="/login">Sign in</a>'


@app.get("/login")
def login():
    state["s"] = secrets.token_urlsafe(16)
    q = urllib.parse.urlencode({
        "client_id": CLIENT_ID, "response_type": "code", "scope": "agent:invoke",
        "resource": RESOURCE, "redirect_uri": REDIRECT, "state": state["s"]})
    return RedirectResponse(f"{AS}/v1/authorize?{q}")


@app.get("/callback", response_class=HTMLResponse)
def callback(code: str):
    # redeem the one-time code with the client secret (this app has one, the agent's client does not)
    r = httpx.post(f"{AS}/v1/token", auth=(CLIENT_ID, CLIENT_SECRET), data={
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": REDIRECT, "resource": RESOURCE})
    if r.status_code != 200:
        return f"<pre>Okta error {r.status_code}: {r.text}</pre>"
    token = r.json()["access_token"]
    state["access_token"] = token
    claims = jwt.decode(token, options={"verify_signature": False})   # print claims only, never the token
    print("access token claims:", json.dumps(claims, indent=2))
    return (f"<h3>Access token claims</h3><pre>{json.dumps(claims, indent=2)}</pre>"
            '<a href="/invoke">Send this token to the agent</a>')


@app.get("/invoke", response_class=HTMLResponse)
def invoke():
    # No AWS keys: the Okta access token itself is the credential (AgentCore validates it)
    r = httpx.post(
        f"https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/{urllib.parse.quote(ARN, safe='')}/invocations",
        params={"qualifier": "DEFAULT"}, timeout=120,
        headers={"Authorization": f"Bearer {state['access_token']}",
                 "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": "web-app-session-" + secrets.token_hex(16)},
        json={"prompt": "Tell me a joke, then tell me who is behind this request"})
    if r.status_code != 200:
        return f"<pre>AgentCore error {r.status_code}: {r.text}</pre>"
    data = r.json()
    return f"<h3>Agent log</h3><pre>{chr(10).join(data.get('log', [str(data)]))}</pre>"


if __name__ == "__main__":
    uvicorn.run(app, port=8000)
