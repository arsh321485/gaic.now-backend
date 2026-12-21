import json
import time
from unittest.mock import MagicMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import Client

from apps.teams_bot import auth, bot_api, install
from apps.teams_bot.models import TeamsWorkspace
from apps.users.models import User

URL = "/api/v1/teams/bot/messages/"
TENANT = "11111111-2222-3333-4444-555555555555"
GROUP = "aaaa1111-0000-0000-0000-000000000001"
BOT = "28:test-client"
SERVICE = "https://smba.trafficmanager.net/in/"
DASHBOARD_ID = "19:dash@thread.tacv2"
DASHBOARD_URL = (
    "https://teams.microsoft.com/l/channel/19%3Adash%40thread.tacv2/ISO42001%20Dashboard"
)
INSTALLER = "bbbbbbbb-0000-0000-0000-000000000002"


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body or {}
        self.text = str(self._body)

    def json(self):
        return self._body


def channel(name):
    if name == install.DASHBOARD_CHANNEL:
        return {"id": DASHBOARD_ID, "displayName": name, "webUrl": DASHBOARD_URL}
    return {"id": f"19:{name}@thread.tacv2", "displayName": name, "webUrl": f"https://t/{name}"}


class FakeGraph:
    """App-only Graph for one team: lists `existing` channels, creates the rest."""

    def __init__(
        self, existing=("General",), create_status=201, list_status=200, rename_status=204
    ):
        self.existing = list(existing)
        self.create_status = create_status
        self.list_status = list_status
        self.rename_status = rename_status
        self.created = []
        self.renamed = []

    def __call__(self, method, path, tenant_id, **kwargs):
        assert tenant_id == TENANT and path.startswith(f"/teams/{GROUP}")
        if method == "PATCH":
            self.renamed.append((path, kwargs["json"]["displayName"]))
            return FakeResponse(self.rename_status)
        if method == "GET":
            return FakeResponse(self.list_status, {"value": [channel(n) for n in self.existing]})
        name = kwargs["json"]["displayName"]
        if self.create_status != 201:
            return FakeResponse(self.create_status)
        self.created.append(name)
        return FakeResponse(201, channel(name))


def install_activity(kind="conversationUpdate", team_name="iso42001ready"):
    activity = {
        "type": kind,
        "serviceUrl": SERVICE,
        "recipient": {"id": BOT},
        "from": {"id": "29:x", "aadObjectId": INSTALLER},
        "conversation": {"id": "19:general@thread.tacv2"},
        "channelData": {
            "tenant": {"id": TENANT},
            "team": {"id": "19:general@thread.tacv2", "aadGroupId": GROUP, "name": team_name},
        },
    }
    if kind == "installationUpdate":
        activity["action"] = "add"
    else:
        activity["membersAdded"] = [{"id": BOT}]
    return activity


@pytest.fixture(autouse=True)
def bot_settings(settings):
    settings.MICROSOFT_CLIENT_ID = "test-client"


@pytest.fixture
def trusted():
    """Skip Bot Framework signature checks (tested separately below)."""
    with patch("apps.teams_bot.views.verify_request", return_value={}):
        yield


@pytest.fixture
def connector():
    with (
        patch("apps.teams_bot.bot_api.post_to_channel") as post,
        patch("apps.teams_bot.bot_api.reply") as reply,
    ):
        yield MagicMock(post=post, reply=reply)


def send(activity):
    return Client().post(URL, json.dumps(activity), content_type="application/json")


def run_install(graph, activity=None):
    with patch("apps.teams_bot.bot_api.graph", graph):
        return send(activity or install_activity())


# --- installing the app into a team ---------------------------------------------------


def test_install_creates_dashboard_and_posts_onboarding_card(trusted, connector, db):
    installer = User.objects.create_user(
        "priya@contoso.com", email="priya@contoso.com", ms_oid=INSTALLER, ms_tenant_id=TENANT
    )
    graph = FakeGraph()
    assert run_install(graph).status_code == 200

    assert graph.created == ["ISO42001 Dashboard"]
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "ready" and ws.team_id == GROUP and ws.team_name == "iso42001ready"
    assert ws.dashboard_channel_id == DASHBOARD_ID and ws.web_url == DASHBOARD_URL
    assert ws.created_by == installer

    service_url, tenant_id, channel_id, activity = connector.post.call_args.args
    assert (service_url, tenant_id, channel_id) == (SERVICE, TENANT, DASHBOARD_ID)
    card = activity["attachments"][0]
    assert card["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert "What iso42001ready will be able to do" in json.dumps(card["content"]["body"])


def test_installation_update_event_is_handled_too(trusted, connector, db):
    graph = FakeGraph()
    run_install(graph, install_activity("installationUpdate"))
    assert graph.created == ["ISO42001 Dashboard"]
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).status == "ready"


ALL_CHANNELS = ["General", *(name for name, _ in install.CHANNELS)]


def test_redelivered_install_creates_nothing_and_does_not_repeat_welcome(trusted, connector, db):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=GROUP, status="ready", bot_installed=True
    )
    graph = FakeGraph(existing=ALL_CHANNELS)
    run_install(graph)

    assert graph.created == []
    connector.post.assert_not_called()
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).web_url == DASHBOARD_URL


def test_bot_added_to_team_made_by_teams_setup_welcomes_once(trusted, connector, db):
    # Teams setup (login) already created the team and channels; the bot comes later.
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=GROUP, status="ready")
    graph = FakeGraph(existing=ALL_CHANNELS)
    run_install(graph)
    run_install(graph)  # Teams redelivers the event

    assert graph.created == []
    connector.post.assert_called_once()
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).bot_installed is True


def test_existing_dashboard_is_reused_and_other_channels_left_alone(trusted, connector, db):
    graph = FakeGraph(existing=["General", "gaic dashboard", "GAIC Alerts"])
    run_install(graph)
    assert graph.created == []
    assert install.CHANNELS == [(install.DASHBOARD_CHANNEL, install.CHANNELS[0][1])]
    connector.post.assert_called_once()


def test_dashboard_named_before_the_rename_is_used_and_renamed(trusted, connector, db):
    """A team that has "GAIC Dashboard" gets no second dashboard: that one is renamed."""
    graph = FakeGraph(existing=["General", "GAIC Dashboard"])
    run_install(graph)
    assert graph.created == []
    assert graph.renamed == [
        (f"/teams/{GROUP}/channels/19:GAIC Dashboard@thread.tacv2", "ISO42001 Dashboard")
    ]
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.dashboard_channel_id == "19:GAIC Dashboard@thread.tacv2"  # same channel
    connector.post.assert_called_once()


def test_team_with_the_old_name_is_renamed(trusted, connector, db):
    graph = FakeGraph(existing=["General", "ISO42001 Dashboard"])
    run_install(graph, install_activity(team_name="GAIC.now"))
    assert graph.renamed == [(f"/teams/{GROUP}", "iso42001ready")]
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).team_name == "iso42001ready"


def test_names_someone_chose_are_left_alone(trusted, connector, db):
    graph = FakeGraph(existing=["General", "GAIC Dashboard", "ISO42001 Dashboard"])
    run_install(graph, install_activity(team_name="Compliance HQ"))
    assert graph.renamed == []  # the old channel stays: the team has the new one already
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).team_name == "Compliance HQ"


def test_a_refused_rename_does_not_stop_the_setup(trusted, connector, db):
    graph = FakeGraph(existing=["General", "GAIC Dashboard"], rename_status=403)
    run_install(graph, install_activity(team_name="GAIC.now"))
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "ready" and ws.team_name == "GAIC.now"
    assert ws.dashboard_channel_id == "19:GAIC Dashboard@thread.tacv2"


def test_updating_the_app_renames_without_a_second_welcome(trusted, connector, db):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=GROUP, status="ready", bot_installed=True
    )
    upgrade = install_activity("installationUpdate", team_name="GAIC.now")
    upgrade["action"] = "add-upgrade"
    graph = FakeGraph(existing=["General", "GAIC Dashboard"])
    run_install(graph, upgrade)
    assert len(graph.renamed) == 2
    connector.post.assert_not_called()


def test_install_without_installer_account_still_works(trusted, connector, db):
    run_install(FakeGraph())
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "ready" and ws.created_by is None


def test_graph_failure_marks_failed_but_acknowledges_teams(trusted, connector, db):
    res = run_install(FakeGraph(list_status=403))
    assert res.status_code == 200
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "failed" and "403" in ws.error


def test_channel_creation_refused_keeps_team_without_dashboard(trusted, connector, db):
    run_install(FakeGraph(create_status=403))
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "ready" and ws.web_url == ""
    connector.post.assert_not_called()


def test_reinstall_into_another_team_moves_the_workspace(trusted, connector, db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="old-team", status="removed")
    run_install(FakeGraph())
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.team_id == GROUP and ws.status == "ready"
    assert TeamsWorkspace.objects.count() == 1


def test_personal_install_provisions_nothing(trusted, connector, db):
    activity = install_activity()
    del activity["channelData"]["team"]
    graph = MagicMock()
    with patch("apps.teams_bot.bot_api.graph", graph):
        assert send(activity).status_code == 200
    graph.assert_not_called()
    assert not TeamsWorkspace.objects.exists()


@pytest.mark.parametrize("kind", ["conversationUpdate", "installationUpdate"])
def test_removing_the_app_marks_workspace_removed(trusted, connector, db, kind):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=GROUP, status="ready", bot_installed=True
    )
    activity = install_activity(kind)
    if kind == "installationUpdate":
        activity["action"] = "remove"
    else:
        activity["membersAdded"] = []
        activity["membersRemoved"] = [{"id": BOT}]
    send(activity)
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "removed" and ws.bot_installed is False


def test_message_gets_a_help_reply(trusted, connector, db):
    activity = {
        "type": "message",
        "id": "act-1",
        "text": "hi",
        "serviceUrl": SERVICE,
        "conversation": {"id": "19:general@thread.tacv2"},
    }
    send(activity)
    service_url, incoming, reply = connector.reply.call_args.args
    assert service_url == SERVICE and incoming["id"] == "act-1"
    assert "iso42001ready" in reply["text"]


# --- request authentication ------------------------------------------------------------


def test_requests_without_valid_bot_token_are_rejected(db):
    assert send(install_activity()).status_code == 401
    res = Client().post(
        URL,
        json.dumps(install_activity()),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer not-a-jwt",
    )
    assert res.status_code == 401
    assert not TeamsWorkspace.objects.exists()


@pytest.fixture(scope="module")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_token(key, **overrides):
    claims = {
        "iss": auth.ISSUER,
        "aud": "test-client",
        "exp": int(time.time()) + 300,
        **overrides,
    }
    return jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def jwks(rsa_key):
    client = MagicMock()
    client.get_signing_key_from_jwt.return_value = MagicMock(key=rsa_key.public_key())
    with patch("apps.teams_bot.auth._jwks", return_value=client):
        yield


def test_valid_bot_framework_token_is_accepted(jwks, rsa_key):
    claims = auth.verify_request(f"Bearer {make_token(rsa_key)}")
    assert claims["aud"] == "test-client"


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "someone-elses-bot"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 60},
    ],
)
def test_wrong_audience_issuer_or_expired_token_is_rejected(jwks, rsa_key, overrides):
    with pytest.raises(auth.BotAuthError):
        auth.verify_request(f"Bearer {make_token(rsa_key, **overrides)}")


def test_token_signed_by_another_key_is_rejected(jwks):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(auth.BotAuthError):
        auth.verify_request(f"Bearer {make_token(other)}")


@pytest.mark.parametrize(
    "issuer",
    [
        f"https://sts.windows.net/{TENANT}/",
        f"https://login.microsoftonline.com/{TENANT}/v2.0",
    ],
)
def test_single_tenant_bot_token_from_our_entra_tenant_is_accepted(settings, jwks, rsa_key, issuer):
    settings.MICROSOFT_BOT_TENANT_ID = TENANT
    claims = auth.verify_request(f"Bearer {make_token(rsa_key, iss=issuer)}")
    assert claims["iss"] == issuer


def test_entra_token_from_another_tenant_is_rejected(settings, jwks, rsa_key):
    settings.MICROSOFT_BOT_TENANT_ID = TENANT
    other = "https://sts.windows.net/99999999-0000-0000-0000-000000000000/"
    with pytest.raises(auth.BotAuthError, match="Untrusted issuer"):
        auth.verify_request(f"Bearer {make_token(rsa_key, iss=other)}")


def test_each_issuer_uses_its_own_signing_keys(settings):
    settings.MICROSOFT_BOT_TENANT_ID = TENANT
    auth._jwk_clients.clear()
    try:
        assert auth._jwks(auth.ISSUER).uri == auth.JWKS_URL
        entra = auth._jwks(f"https://sts.windows.net/{TENANT}/").uri
        assert entra == f"https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys"
    finally:
        auth._jwk_clients.clear()


def test_reply_encodes_ids_and_addresses_the_user():
    activity = {
        "id": "act|1",
        "conversation": {"id": "conv|abc"},
        "from": {"id": "user-1"},
        "recipient": {"id": "bot-1"},
    }
    with (
        patch("apps.teams_bot.bot_api.connector_token", return_value="t"),
        patch("apps.teams_bot.bot_api.requests.request") as request,
    ):
        request.return_value = MagicMock(status_code=200, content=b"{}", json=lambda: {})
        bot_api.reply("https://webchat.botframework.com/", activity, {"type": "message"})
    method, url = request.call_args.args
    body = request.call_args.kwargs["json"]
    assert url == "https://webchat.botframework.com/v3/conversations/conv%7Cabc/activities/act%7C1"
    assert body["from"] == {"id": "bot-1"} and body["recipient"] == {"id": "user-1"}
    assert body["replyToId"] == "act|1"


# --- public app info -------------------------------------------------------------------


def test_teams_app_info_for_frontend(settings):
    res = Client().get("/api/v1/teams/app/")
    assert res.json() == {
        "app_id": settings.TEAMS_APP_ID,
        "install_url": f"https://teams.microsoft.com/l/app/{settings.TEAMS_APP_ID}",
    }
