"""
Verify that a POST to the bot endpoint really comes from the Bot Framework
Connector (Microsoft Teams), not from anyone who found the URL.

Tokens are issued either by Bot Framework (iss https://api.botframework.com) or,
for single-tenant bots, by our own Microsoft Entra tenant; each is checked
against its issuer's published signing keys.

https://learn.microsoft.com/azure/bot-service/rest-api/bot-framework-rest-connector-authentication
"""

import jwt
from django.conf import settings
from jwt import PyJWKClient

ISSUER = "https://api.botframework.com"
JWKS_URL = "https://login.botframework.com/v1/.well-known/keys"

_jwk_clients = {}


class BotAuthError(Exception):
    pass


def _entra_issuers():
    tenant = settings.MICROSOFT_BOT_TENANT_ID
    if not tenant:
        return set()
    return {
        f"https://sts.windows.net/{tenant}/",
        f"https://login.microsoftonline.com/{tenant}/v2.0",
    }


def _jwks(issuer=ISSUER):
    """Signing keys for a trusted issuer (Bot Framework, or our Entra tenant)."""
    if issuer not in _jwk_clients:
        url = (
            JWKS_URL
            if issuer == ISSUER
            else f"https://login.microsoftonline.com/{settings.MICROSOFT_BOT_TENANT_ID}/discovery/v2.0/keys"
        )
        _jwk_clients[issuer] = PyJWKClient(url)
    return _jwk_clients[issuer]


def verify_request(auth_header):
    """Return the token claims, or raise BotAuthError."""
    if not auth_header or not auth_header.startswith("Bearer "):
        raise BotAuthError("Missing or malformed Authorization header")
    token = auth_header.removeprefix("Bearer ").strip()
    try:
        # Unverified read only to pick which issuer's keys to check against.
        issuer = jwt.decode(token, options={"verify_signature": False}).get("iss", "")
    except jwt.PyJWTError as exc:
        raise BotAuthError(f"Unreadable token: {exc}") from exc

    trusted = {ISSUER, *_entra_issuers()}
    if issuer not in trusted:
        raise BotAuthError(f"Untrusted issuer {issuer!r}")
    try:
        key = _jwks(issuer).get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.MICROSOFT_CLIENT_ID,
            issuer=issuer,
            options={"require": ["exp", "iss", "aud"]},
        )
    except Exception as exc:
        raise BotAuthError(f"Invalid token from {issuer}: {exc}") from exc
