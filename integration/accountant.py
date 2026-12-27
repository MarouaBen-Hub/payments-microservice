"""Read-only OAuth demo. Configure the exact redirect URI in the Keycloak public client."""
import base64
import hashlib
import os
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

REDIRECT = "http://127.0.0.1:8765/callback"


def challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def login(issuer, client_id):
    if not issuer.startswith("https://"):
        raise ValueError("HTTPS issuer required")
    discovery = httpx.get(issuer.rstrip("/") + "/.well-known/openid-configuration")
    discovery.raise_for_status()
    config = discovery.json()
    if config["issuer"] != issuer or any(not config[key].startswith("https://") for key in
                                         ("authorization_endpoint", "token_endpoint")):
        raise ValueError("Invalid discovery metadata")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    codes = []

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never print the authorization code.

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            if url.path != "/callback" or params.get("state") != [state] or len(params.get("code", [])) != 1:
                self.send_error(400)
                return
            codes.append(params["code"][0])
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b"Return to the terminal.")

    with HTTPServer(("127.0.0.1", 8765), Callback) as server:
        server.timeout = 1
        url = config["authorization_endpoint"] + "?" + urlencode({
            "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
            "state": state, "scope": "openid payments.read", "code_challenge_method": "S256",
            "code_challenge": challenge(verifier)})
        webbrowser.open(url)
        deadline = time.monotonic() + 180
        while not codes:
            if time.monotonic() >= deadline:
                raise TimeoutError("Login expired")
            server.handle_request()
    token = httpx.post(config["token_endpoint"], data={
        "grant_type": "authorization_code", "client_id": client_id, "code": codes[0],
        "redirect_uri": REDIRECT, "code_verifier": verifier})
    token.raise_for_status()
    return token.json()["access_token"]


if __name__ == "__main__":
    api = os.environ["PAYMENTS_API"].rstrip("/")
    if not api.startswith("https://"):
        raise ValueError("HTTPS API required")
    access = login(os.environ["JWT_ISSUER"], os.environ["ACCOUNTANT_CLIENT_ID"])
    response = httpx.get(api + "/api/payments", headers={"Authorization": "Bearer " + access})
    response.raise_for_status()
    print("GET /api/payments", response.status_code, "transactions:", len(response.json()))
