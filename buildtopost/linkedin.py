"""LinkedIn OAuth and posting integration for BuildToPost.

Uses LinkedIn's OAuth 2.0 flow and the ugcPosts v2 API endpoint.

OAuth flow:
  1. Spin up a temporary local HTTP server on localhost:8765
  2. Open LinkedIn authorization URL in user's browser
  3. Catch the callback automatically, exchange code for tokens
  4. Store access_token, refresh_token, token_expiry via keyring

Posting:
  - POST https://api.linkedin.com/v2/ugcPosts with w_member_social scope
  - Returns the post URL on success
"""

from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import keyring
from rich.console import Console

console = Console()

# ---------------------------------------------------------------------------
# Keyring keys
# ---------------------------------------------------------------------------

_KEYRING_SERVICE = "buildtopost-linkedin"
_ACCESS_TOKEN_KEY = "access_token"
_REFRESH_TOKEN_KEY = "refresh_token"
_EXPIRY_KEY = "token_expiry"

# ---------------------------------------------------------------------------
# LinkedIn OAuth constants
# ---------------------------------------------------------------------------

_AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
_UGCPOSTS_URL = "https://api.linkedin.com/v2/ugcPosts"
_REGISTER_UPLOAD_URL = "https://api.linkedin.com/v2/assets?action=registerUpload"
_ME_URL = "https://api.linkedin.com/v2/userinfo"
_VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".wmv"}
_SCOPE = "openid profile w_member_social"
_REDIRECT_URI = "http://localhost:8765/callback"
_CALLBACK_PORT = 8765


# ---------------------------------------------------------------------------
# Token storage (keyring)
# ---------------------------------------------------------------------------

def _store_tokens(access_token: str, refresh_token: str, expires_in: int) -> None:
    expiry = datetime.now(tz=timezone.utc) + timedelta(seconds=expires_in)
    keyring.set_password(_KEYRING_SERVICE, _ACCESS_TOKEN_KEY, access_token)
    keyring.set_password(_KEYRING_SERVICE, _REFRESH_TOKEN_KEY, refresh_token)
    keyring.set_password(_KEYRING_SERVICE, _EXPIRY_KEY, expiry.isoformat())


def _load_access_token() -> Optional[str]:
    return keyring.get_password(_KEYRING_SERVICE, _ACCESS_TOKEN_KEY)


def _load_token_expiry() -> Optional[datetime]:
    raw = keyring.get_password(_KEYRING_SERVICE, _EXPIRY_KEY)
    if raw:
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    return None


def _is_token_valid() -> bool:
    token = _load_access_token()
    if not token:
        return False
    expiry = _load_token_expiry()
    if expiry is None:
        return True  # Assume valid if no expiry stored
    # Consider expired 5 minutes early to avoid edge cases
    return datetime.now(tz=timezone.utc) < (expiry - timedelta(minutes=5))


def check_token_status() -> Tuple[bool, str]:
    """Check LinkedIn token validity.

    Returns:
        (is_valid: bool, message: str)
    """
    token = _load_access_token()
    if not token:
        return False, "No LinkedIn token found. Run `b2p auth` to authenticate."

    expiry = _load_token_expiry()
    if expiry is None:
        return True, "Token found (no expiry stored — assumed valid)."

    now = datetime.now(tz=timezone.utc)
    if now >= expiry:
        diff = now - expiry
        return False, f"Token expired {_format_delta(diff)} ago. Run `b2p auth` to re-authenticate."

    remaining = expiry - now
    return True, f"Token valid — expires in {_format_delta(remaining)}."


def _format_delta(delta: timedelta) -> str:
    total_seconds = int(delta.total_seconds())
    if total_seconds < 60:
        return f"{total_seconds}s"
    elif total_seconds < 3600:
        return f"{total_seconds // 60}m"
    elif total_seconds < 86400:
        return f"{total_seconds // 3600}h"
    else:
        return f"{total_seconds // 86400}d"


# ---------------------------------------------------------------------------
# OAuth callback server
# ---------------------------------------------------------------------------

class _OAuthCallbackHandler(BaseHTTPRequestHandler):
    """Minimal HTTP handler that captures the OAuth callback code."""

    auth_code: Optional[str] = None
    error: Optional[str] = None

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/callback":
            params = parse_qs(parsed.query)
            if "code" in params:
                _OAuthCallbackHandler.auth_code = params["code"][0]
                self._send_success()
            elif "error" in params:
                _OAuthCallbackHandler.error = params.get("error_description", ["Unknown error"])[0]
                self._send_error()
            else:
                self._send_error()
        else:
            self.send_response(404)
            self.end_headers()

    def _send_success(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(
            b"<html><body style='font-family:sans-serif;text-align:center;padding:60px'>"
            b"<h2>&#10003; Authentication successful!</h2>"
            b"<p>You can close this tab and return to the terminal.</p>"
            b"</body></html>"
        )

    def _send_error(self):
        self.send_response(400)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(
            b"<html><body style='font-family:sans-serif;text-align:center;padding:60px'>"
            b"<h2>&#10007; Authentication failed</h2>"
            b"<p>Please return to the terminal for details.</p>"
            b"</body></html>"
        )

    def log_message(self, format, *args):  # noqa: A002
        pass  # Suppress default HTTP server logs


def _run_callback_server(server: HTTPServer) -> None:
    """Handle exactly one request then stop."""
    server.handle_request()


# ---------------------------------------------------------------------------
# OAuth flow
# ---------------------------------------------------------------------------

def auth_flow(client_id: str, client_secret: str) -> bool:
    """Run the LinkedIn OAuth browser flow.

    Args:
        client_id: LinkedIn app client ID.
        client_secret: LinkedIn app client secret.

    Returns:
        True if authentication succeeded, False otherwise.
    """
    import secrets as _secrets
    state = _secrets.token_urlsafe(16)

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": _REDIRECT_URI,
        "state": state,
        "scope": _SCOPE,
    }
    auth_url = f"{_AUTH_URL}?{urlencode(params)}"

    # Reset callback handler state
    _OAuthCallbackHandler.auth_code = None
    _OAuthCallbackHandler.error = None

    # Start callback server
    try:
        server = HTTPServer(("localhost", _CALLBACK_PORT), _OAuthCallbackHandler)
    except OSError as e:
        console.print(
            f"[bold red][ERROR][/bold red] Could not start OAuth callback server on port {_CALLBACK_PORT}: {e}"
        )
        console.print(
            "  [dim]Make sure nothing else is using that port and try again.[/dim]"
        )
        return False

    # Open browser
    console.print(
        f"\n  Opening LinkedIn authorization in your browser...\n"
        f"  If it doesn't open, visit:\n  [link={auth_url}]{auth_url}[/link]\n"
    )
    webbrowser.open(auth_url)

    # Wait for callback (blocking — one request)
    console.print("  [dim]Waiting for LinkedIn authorization...[/dim]")
    server_thread = threading.Thread(target=_run_callback_server, args=(server,), daemon=True)
    server_thread.start()
    server_thread.join(timeout=120)  # 2 minute timeout
    server.server_close()

    if _OAuthCallbackHandler.error:
        console.print(
            f"[bold red][ERROR][/bold red] LinkedIn denied authorization: "
            f"{_OAuthCallbackHandler.error}"
        )
        return False

    if not _OAuthCallbackHandler.auth_code:
        console.print(
            "[bold red][ERROR][/bold red] Authorization timed out or no code received. "
            "Please try `b2p auth` again."
        )
        return False

    # Exchange code for tokens
    return _exchange_code(
        code=_OAuthCallbackHandler.auth_code,
        client_id=client_id,
        client_secret=client_secret,
    )


def _exchange_code(code: str, client_id: str, client_secret: str) -> bool:
    """Exchange the OAuth authorization code for access/refresh tokens."""
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.post(
                _TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": _REDIRECT_URI,
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        console.print(
            f"[bold red][ERROR][/bold red] Token exchange failed (HTTP {e.response.status_code}): "
            f"{e.response.text}"
        )
        return False
    except Exception as e:
        console.print(f"[bold red][ERROR][/bold red] Token exchange error: {e}")
        return False

    data = resp.json()
    access_token = data.get("access_token")
    refresh_token = data.get("refresh_token", "")
    expires_in = data.get("expires_in", 5183999)  # LinkedIn default ~60 days

    if not access_token:
        console.print(
            f"[bold red][ERROR][/bold red] No access_token in response: {data}"
        )
        return False

    _store_tokens(access_token, refresh_token, expires_in)
    console.print(
        f"  [green]✓ Authentication successful![/green] "
        f"Token stored securely (valid for ~{expires_in // 86400} days)."
    )
    return True


# ---------------------------------------------------------------------------
# LinkedIn posting
# ---------------------------------------------------------------------------

def _get_linkedin_person_urn(access_token: str) -> Optional[str]:
    """Fetch the user's LinkedIn person URN via OpenID userinfo endpoint.

    Requires openid + profile scopes (granted by
    'Sign In with LinkedIn using OpenID Connect' product).
    """
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.get(
                _ME_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            resp.raise_for_status()
            data = resp.json()
            sub = data.get("sub")  # OpenID sub is the LinkedIn person ID
            if sub:
                return f"urn:li:person:{sub}"
    except Exception:
        pass
    return None


def _upload_media_asset(
    client: httpx.Client,
    access_token: str,
    person_urn: str,
    file_path: Path,
    is_video: bool,
) -> str:
    """Register and upload a single image or video file to LinkedIn Assets API."""
    recipe = (
        "urn:li:digitalmediaRecipe:feedshare-video"
        if is_video
        else "urn:li:digitalmediaRecipe:feedshare-image"
    )
    register_payload = {
        "registerUploadRequest": {
            "recipes": [recipe],
            "owner": person_urn,
            "serviceRelationships": [
                {
                    "relationshipType": "OWNER",
                    "identifier": "urn:li:userGeneratedContent",
                }
            ],
        }
    }

    reg_resp = client.post(
        _REGISTER_UPLOAD_URL,
        json=register_payload,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "X-Restli-Protocol-Version": "2.0.0",
        },
        timeout=30,
    )
    reg_resp.raise_for_status()
    value = reg_resp.json()["value"]
    asset_urn = value["asset"]
    upload_url = value["uploadMechanism"][
        "com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"
    ]["uploadUrl"]

    content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    put_resp = client.put(
        upload_url,
        content=file_path.read_bytes(),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": content_type,
        },
        timeout=300 if is_video else 60,
    )
    put_resp.raise_for_status()
    return asset_urn


def post_to_linkedin(
    draft_text: str,
    media_paths: Optional[list[Path]] = None,
) -> Tuple[bool, str]:
    """Post the approved draft (with optional media) to LinkedIn via ugcPosts.

    Returns:
        (success: bool, message: str)
        On success, message contains the post URL.
        On failure, message contains a human-readable error.
    """
    if not _is_token_valid():
        return False, (
            "Your LinkedIn session has expired (or no token found). "
            "Run `b2p auth` to re-authenticate, then re-run this command "
            "— your draft has been saved."
        )

    access_token = _load_access_token()

    # Get person URN
    person_urn = _get_linkedin_person_urn(access_token)
    if not person_urn:
        return False, (
            "[ERROR] Could not retrieve your LinkedIn profile ID. "
            "Check your token is valid with `b2p status`."
        )

    share_content: dict = {
        "shareCommentary": {
            "text": draft_text,
        },
        "shareMediaCategory": "NONE",
    }

    payload = {
        "author": person_urn,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": share_content,
        },
        "visibility": {
            "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC",
        },
    }

    try:
        with httpx.Client(timeout=30) as client:
            if media_paths:
                is_video = media_paths[0].suffix.lower() in _VIDEO_EXTENSIONS
                media_items = []
                for path in media_paths:
                    console.print(f"  [dim]Uploading {path.name}...[/dim]")
                    asset_urn = _upload_media_asset(
                        client, access_token, person_urn, path, is_video
                    )
                    media_items.append({"status": "READY", "media": asset_urn})
                share_content["shareMediaCategory"] = "VIDEO" if is_video else "IMAGE"
                share_content["media"] = media_items

            resp = client.post(
                _UGCPOSTS_URL,
                json=payload,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                    "X-Restli-Protocol-Version": "2.0.0",
                },
            )

            # Detect specific auth expiry errors
            if resp.status_code in (401, 403):
                error_body = resp.text
                return False, (
                    f"Your LinkedIn session expired or was revoked (HTTP {resp.status_code}). "
                    "Run `b2p auth` to re-authenticate, then re-run this command "
                    "— your draft has been saved.\n"
                    f"LinkedIn error: {error_body}"
                )

            # Rate limit
            if resp.status_code == 429:
                return False, (
                    f"LinkedIn rate limit hit: {resp.text}\n"
                    "You can post again once the limit resets."
                )

            resp.raise_for_status()

    except httpx.TimeoutException:
        return False, (
            "LinkedIn API call timed out after 30s. "
            "Check your internet connection and try again."
        )
    except httpx.HTTPStatusError as e:
        return False, f"LinkedIn API error (HTTP {e.response.status_code}): {e.response.text}"
    except Exception as e:
        return False, f"Unexpected error posting to LinkedIn: {e}"

    # Extract post ID from response header (LinkedIn returns it in X-RestLi-Id)
    post_id = resp.headers.get("x-restli-id", "")
    if post_id:
        post_url = f"https://www.linkedin.com/feed/update/{post_id}/"
        return True, f"Posted! View it at: {post_url}"
    else:
        return True, "Posted successfully! Check your LinkedIn profile to see it."
