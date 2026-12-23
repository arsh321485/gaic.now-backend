"""
Outgoing calls for the Teams bot: Bot Connector (send messages) and app-only
Microsoft Graph (create channels with the team's RSC grant).
"""

import base64
import json
import time
from urllib.parse import quote

import requests
from django.conf import settings

TIMEOUT = 15
CONNECTOR_SCOPE = "https://api.botframework.com/.default"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"

# (tenant, scope) -> (token, expires_at); tokens live ~1 hour.
_tokens = {}


class BotApiError(Exception):
    pass


def _client_credentials_token(tenant_id, scope):
    cached = _tokens.get((tenant_id, scope))
    if cached and time.time() < cached[1] - 60:
        return cached[0]
    resp = requests.post(
        f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token",
        data={
            "grant_type": "client_credentials",
            "client_id": settings.MICROSOFT_CLIENT_ID,
            "client_secret": settings.MICROSOFT_CLIENT_SECRET,
            "scope": scope,
        },
        timeout=TIMEOUT,
    )
    data = resp.json()
    if "access_token" not in data:
        raise BotApiError(f"Token for {tenant_id} failed: {data.get('error')}")
    _tokens[(tenant_id, scope)] = (data["access_token"], time.time() + int(data["expires_in"]))
    return data["access_token"]


def connector_token():
    """Bot Connector token. Single-tenant bot: issued by our own (home) tenant."""
    return _client_credentials_token(settings.MICROSOFT_BOT_TENANT_ID, CONNECTOR_SCOPE)


def graph_app_token(tenant_id):
    """
    App-only Graph token for the CUSTOMER's tenant. Installing the Teams app
    into a team grants its RSC permissions (Channel.Create.Group, ...) to
    tokens issued for that tenant; no admin consent is involved.
    """
    return _client_credentials_token(tenant_id, GRAPH_SCOPE)


def graph_app_roles(tenant_id, fresh=False):
    """
    The Application permissions an admin granted us in this tenant (the token's "roles").
    RSC grants are not listed. `fresh` skips the cached token, e.g. right after a grant.
    """
    if fresh:
        _tokens.pop((tenant_id, GRAPH_SCOPE), None)
    payload = graph_app_token(tenant_id).split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return set(claims.get("roles") or [])


def graph(method, path, tenant_id, **kwargs):
    return requests.request(
        method,
        f"https://graph.microsoft.com/v1.0{path}",
        headers={"Authorization": f"Bearer {graph_app_token(tenant_id)}"},
        timeout=TIMEOUT,
        **kwargs,
    )


def _connector(method, service_url, path, payload):
    resp = requests.request(
        method,
        f"{service_url.rstrip('/')}/v3/conversations{path}",
        headers={"Authorization": f"Bearer {connector_token()}"},
        json=payload,
        timeout=TIMEOUT,
    )
    if resp.status_code >= 300:
        raise BotApiError(f"Connector {method} {path} failed: {resp.status_code} {resp.text[:300]}")
    return resp.json() if resp.content else {}


def post_to_channel(service_url, tenant_id, channel_id, activity):
    """Start a new post (thread) in a team channel."""
    return _connector(
        "POST",
        service_url,
        "",
        {
            "isGroup": True,
            "channelData": {"channel": {"id": channel_id}, "tenant": {"id": tenant_id}},
            "activity": activity,
        },
    )


def reply(service_url, activity, reply_activity):
    """Reply in the conversation an incoming activity came from."""
    conversation_id = quote(activity["conversation"]["id"], safe="")
    activity_id = quote(activity["id"], safe="")
    return _connector(
        "POST",
        service_url,
        f"/{conversation_id}/activities/{activity_id}",
        {
            **reply_activity,
            "replyToId": activity["id"],
            "from": activity.get("recipient"),
            "recipient": activity.get("from"),
            "conversation": activity.get("conversation"),
        },
    )


def member(service_url, conversation_id, member_id):
    """One person in a conversation, with their email / userPrincipalName."""
    return _connector(
        "GET",
        service_url,
        f"/{quote(conversation_id, safe='')}/members/{quote(member_id, safe='')}",
        None,
    )


def send_personal(service_url, tenant_id, channel_id, aad_id, activity):
    """
    A 1:1 message to a member of the team the bot is in (found by their Entra id in
    the roster of `channel_id`), in a new or existing personal conversation.
    """
    roster = _connector("GET", service_url, f"/{quote(channel_id, safe='')}/members", None)
    member = next(
        (m for m in roster if isinstance(m, dict) and m.get("aadObjectId") == aad_id), None
    )
    if not member:
        raise BotApiError(f"{aad_id} is not in the team")
    conversation = _connector(
        "POST",
        service_url,
        "",
        {
            "isGroup": False,
            "bot": {"id": f"28:{settings.MICROSOFT_CLIENT_ID}"},
            "members": [{"id": member["id"]}],
            "tenantId": tenant_id,
            "channelData": {"tenant": {"id": tenant_id}},
        },
    )
    return _connector(
        "POST", service_url, f"/{quote(conversation['id'], safe='')}/activities", activity
    )


def update(service_url, activity, message_id, new_activity):
    """Replace a message the bot posted (in the conversation `activity` came from)."""
    conversation_id = quote(activity["conversation"]["id"], safe="")
    return _connector(
        "PUT",
        service_url,
        f"/{conversation_id}/activities/{quote(message_id, safe='')}",
        {**new_activity, "id": message_id, "conversation": activity.get("conversation")},
    )


def card_activity(card):
    return {
        "type": "message",
        "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}
        ],
    }
