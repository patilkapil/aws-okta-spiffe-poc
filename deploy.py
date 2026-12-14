"""Deploy agent.py to the existing AgentCore runtime. Demo only.

Run:  python3 deploy.py

What it does:
  1. Installs requirements.txt for AgentCore (Linux ARM64, Python 3.13) into build/
  2. Copies agent.py to build/main.py (the runtime's entry point)
  3. Zips build/, uploads the zip to the runtime's S3 bucket
  4. Points the runtime at the new zip and waits until it is READY
AWS keys and the Okta values come from .env (see .env.example).
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import boto3
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env", override=True)

# TODO: replace the values below with your own (these are the author's demo values).
#   REGION     - the AWS region of your AgentCore runtime
#   RUNTIME_ID - AWS console > Bedrock AgentCore > Agent runtime > your runtime > "Runtime ID"
#                (also the last part of the runtime ARN)
#   BUCKET     - the S3 bucket that holds the runtime's code zip. Find it on the runtime's page in the
#                console (code source / artifact location), or with:
#                aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id <RUNTIME_ID>
REGION = "us-east-1"
RUNTIME_ID = "<your-runtime-id>"
BUCKET = "<your-s3-bucket>"   # bucket the runtime already uses

build = HERE / "build"

# 1 + 2: install dependencies for the runtime's platform, add our code as main.py
print("Building package...")
shutil.rmtree(build, ignore_errors=True)
subprocess.run(
    ["uv", "pip", "install", "-r", str(HERE / "requirements.txt"), "--target", str(build),
     "--python-platform", "aarch64-manylinux2014", "--python-version", "3.13", "--only-binary=:all:"],
    check=True,
)
shutil.copy(HERE / "agent.py", build / "main.py")   # the runtime was set up with main.py as its entry point (see entryPoint below)

# 3: zip and upload
zip_path = shutil.make_archive(str(HERE / "agent_package"), "zip", build)
key = f"spiffe-demo-{int(time.time())}.zip"
print(f"Uploading {Path(zip_path).name} to s3://{BUCKET}/{key} ...")
boto3.client("s3", region_name=REGION).upload_file(zip_path, BUCKET, key)

# 4: point the runtime at the new zip (everything else is kept as it is now)
control = boto3.client("bedrock-agentcore-control", region_name=REGION)
current = control.get_agent_runtime(agentRuntimeId=RUNTIME_ID)
control.update_agent_runtime(
    agentRuntimeId=RUNTIME_ID,
    agentRuntimeArtifact={"codeConfiguration": {
        "code": {"s3": {"bucket": BUCKET, "prefix": key}},
        "runtime": "PYTHON_3_13",
        "entryPoint": ["main.py"],
    }},
    roleArn=current["roleArn"],
    networkConfiguration=current["networkConfiguration"],
    protocolConfiguration=current["protocolConfiguration"],
    lifecycleConfiguration=current["lifecycleConfiguration"],
    metadataConfiguration=current["metadataConfiguration"],
    # Inbound authorizer: only a valid Okta token for this agent, from this web app, gets in
    authorizerConfiguration={"customJWTAuthorizer": {
        "discoveryUrl": os.environ["OKTA_AUTH_SERVER"] + "/.well-known/openid-configuration",  # issuer + signing keys
        "allowedAudience": [os.environ["AGENT_RESOURCE_URL"]],               # token aud = the agent's resource URL
        "allowedScopes": ["agent:invoke"],                                   # token scp
        "customClaims": [{                                                   # token cid = the web app's client ID
            "inboundTokenClaimName": "cid", "inboundTokenClaimValueType": "STRING",
            "authorizingClaimMatchValue": {"claimMatchOperator": "EQUALS",
                                           "claimMatchValue": {"matchValueString": os.environ["WEB_CLIENT_ID"]}}}],
    }},
    requestHeaderConfiguration={"requestHeaderAllowlist": ["Authorization"]},   # let the agent read the token
)

print("Waiting for the runtime to be READY...")
while True:
    status = control.get_agent_runtime(agentRuntimeId=RUNTIME_ID)["status"]
    print("  status:", status)
    if status in ("READY", "UPDATE_FAILED", "CREATE_FAILED"):
        break
    time.sleep(5)

print("Done." if status == "READY" else "Deployment failed.", "Test with:  python3 web_app.py")
