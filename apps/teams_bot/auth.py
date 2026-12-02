"""
Verify that a POST to the bot endpoint really comes from the Bot Framework
Connector (Microsoft Teams), not from anyone who found the URL.

https://learn.microsoft.com/azure/bot-service/rest-api/bot-framework-rest-connector-authentication
"""

import jwt
from django.conf import settings
from jwt import PyJWKClient

JWKS_URL = "https://login.botframework.com/v1/.well-known/keys"
ISSUER = "https://api.botframework.com"

_jwk_client = None


class BotAuthError(Exception):
    pass


def _jwks():
    global _jwk_client
    if _jwk_client is None:
        _jwk_client = PyJWKClient(JWKS_URL)
    return _jwk_client


def verify_request(auth_header):
    """Return the token claims, or raise BotAuthError."""
    if not auth_header or not auth_header.startswith("Bearer "):
        raise BotAuthError("Missing or malformed Authorization header")
    token = auth_header.removeprefix("Bearer ").strip()
    try:
        key = _jwks().get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.MICROSOFT_CLIENT_ID,
            issuer=ISSUER,
            options={"require": ["exp", "iss", "aud"]},
        )
    except Exception as exc:
        raise BotAuthError(f"Invalid Bot Framework token: {exc}") from exc
