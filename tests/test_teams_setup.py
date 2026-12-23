import json
from unittest.mock import patch

import pytest
from django.test import Client

from apps.teams_bot import app_package, install, setup
from apps.teams_bot.models import TeamsWorkspace
from apps.users.models import User

TENANT = "11111111-2222-3333-4444-555555555555"
OID = "aaaaaaaa-0000-0000-0000-000000000001"
TEAM_ID = "aaaa1111-0000-0000-0000-000000000001"
TEAM_URL = "https://teams.microsoft.com/l/team/19%3Aabc%40thread.tacv2/conversations?groupId=x"
DASHBOARD_URL = (
    "https://teams.microsoft.com/l/channel/19%3Adash%40thread.tacv2/ISO42001%20Dashboard"
)
FRONTEND = "http://localhost:5173"
CHANNEL_NAMES = [name for name, _ in setup.CHANNELS]


class FakeResponse:
    def __init__(self, status_code, body=None, headers=None):
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}
        self.text = str(self._body)

    def json(self):
        return self._body


def channel_list(names):
    def channel(name):
        url = DASHBOARD_URL if name == install.DASHBOARD_CHANNEL else f"https://t/{name}"
        return {"id": f"19:{name}@thread.tacv2", "displayName": name, "webUrl": url}

    return FakeResponse(200, {"value": [channel(n) for n in names]})


class FakeGraph:
    """Routes (method, path prefix) to queued responses; the longest prefix wins."""

    def __init__(self, routes):
        self.routes = {
            ("GET", f"/teams/{TEAM_ID}/channels"): [channel_list(["General", *CHANNEL_NAMES])],
            ("GET", "/appCatalogs/teamsApps"): [CATALOG],
            ("POST", f"/teams/{TEAM_ID}/installedApps"): [FakeResponse(201)],
            # The basic scopes cannot read the team's apps.
            ("GET", f"/teams/{TEAM_ID}/installedApps"): [FakeResponse(403)],
            **{key: list(responses) for key, responses in routes.items()},
        }
        self.calls = []

    def __call__(self, method, path, token, **kwargs):
        self.calls.append((method, path, kwargs.get("json", kwargs.get("data"))))
        matches = [k for k in self.routes if k[0] == method and path.startswith(k[1])]
        if not matches:
            raise AssertionError(f"unexpected Graph call {method} {path}")
        responses = self.routes[max(matches, key=lambda k: len(k[1]))]
        return responses.pop(0) if len(responses) > 1 else responses[0]

    def posted(self, path):
        return [body for m, p, body in self.calls if m == "POST" and p == path]


TEAM = FakeResponse(200, {"id": TEAM_ID, "displayName": "iso42001ready", "webUrl": TEAM_URL})
NOT_FOUND = FakeResponse(404)
NO_TEAMS = FakeResponse(200, {"value": []})
CREATED = FakeResponse(202, headers={"Content-Location": f"/teams('{TEAM_ID}')"})
CATALOG = FakeResponse(200, {"value": [{"id": "catalog-app-1"}]})


@pytest.fixture
def user(db):
    return User.objects.create_user("priya@contoso.com", email="priya@contoso.com")


@pytest.fixture(autouse=True)
def no_sleep():
    with patch("apps.teams_bot.setup.time.sleep"):
        yield


@pytest.fixture(autouse=True)
def background_now():
    """Publishing runs in a thread; here it runs right away, in the test's connection."""
    with (
        patch("apps.teams_bot.setup._in_background", lambda fn, *args: fn(*args)),
        patch("apps.teams_bot.setup.close_old_connections"),
    ):
        yield


def run(graph, user):
    with patch("apps.teams_bot.setup._graph", graph):
        return setup.ensure_gaic_team("token", user, TENANT)


# --- creating / finding the team ------------------------------------------------------


def test_creates_team_with_gaic_channels_and_opens_dashboard(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [NOT_FOUND, NOT_FOUND, TEAM],
        }
    )
    result = run(graph, user)

    assert result == {
        "status": "ready",
        "team_id": TEAM_ID,
        "team_name": "iso42001ready",
        "web_url": DASHBOARD_URL,
    }
    (body,) = graph.posted("/teams")
    assert body["displayName"] == "iso42001ready" and body["visibility"] == "private"
    assert body["template@odata.bind"].endswith("teamsTemplates('standard')")
    assert [c["displayName"] for c in body["channels"]] == CHANNEL_NAMES
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "ready" and ws.created_by == user and ws.web_url == DASHBOARD_URL


def test_never_creates_channels_separately(user):
    # Channel.Create needs an admin; channels only come with the team itself.
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
        }
    )
    run(graph, user)
    assert not [p for m, p, _ in graph.calls if m == "POST" and "/channels" in p]
    # Neither may be requested: both need an admin and would block Teams setup.
    assert "Channel.Create" not in setup.SCOPES
    assert "TeamsAppInstallation.ReadWriteSelfForTeam" not in setup.SCOPES


def test_new_team_gets_the_gaic_app_installed_with_rsc_consent(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
        }
    )
    assert run(graph, user)["status"] == "ready"

    (body,) = graph.posted(f"/teams/{TEAM_ID}/installedApps")
    assert body["teamsApp@odata.bind"].endswith("/appCatalogs/teamsApps/catalog-app-1")
    consented = body["consentedPermissionSet"]["resourceSpecificPermissions"]
    assert {p["permissionValue"] for p in consented} == set(install.RSC_PERMISSIONS)
    lookup = next(p for m, p, _ in graph.calls if p.startswith("/appCatalogs"))
    assert "1605cee7-af4c-4236-a20f-221a277e9053" in lookup


def test_app_is_not_installed_again_when_the_bot_is_already_there(user):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=TEAM_ID, status="ready", bot_installed=True
    )
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [TEAM]})
    run(graph, user)
    assert graph.posted(f"/teams/{TEAM_ID}/installedApps") == []


def test_existing_team_without_the_bot_gets_it(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="ready")
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [TEAM]})
    run(graph, user)
    assert len(graph.posted(f"/teams/{TEAM_ID}/installedApps")) == 1


def test_install_retries_while_a_new_team_is_not_ready_for_apps(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("POST", f"/teams/{TEAM_ID}/installedApps"): [
                FakeResponse(404),
                FakeResponse(201),
            ],
        }
    )
    run(graph, user)
    assert len(graph.posted(f"/teams/{TEAM_ID}/installedApps")) == 2


@pytest.mark.parametrize(
    "routes",
    [
        {("GET", "/appCatalogs/teamsApps"): [FakeResponse(200, {"value": []})]},
        {("GET", "/appCatalogs/teamsApps"): [FakeResponse(403)]},
        {("POST", f"/teams/{TEAM_ID}/installedApps"): [FakeResponse(403)]},
    ],
)
def test_app_install_problems_never_break_the_team(user, routes):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            **routes,
        }
    )
    result = run(graph, user)
    assert result["status"] == "ready" and result["web_url"] == DASHBOARD_URL


def test_waits_for_dashboard_channel_of_a_new_team(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", f"/teams/{TEAM_ID}/channels"): [
                channel_list(["General"]),
                channel_list(["General"]),
                channel_list(["General", *CHANNEL_NAMES]),
            ],
        }
    )
    assert run(graph, user)["web_url"] == DASHBOARD_URL


def test_team_without_dashboard_channel_opens_the_team(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="ready")
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", f"/teams/{TEAM_ID}/channels"): [channel_list(["General"])],
        }
    )
    assert run(graph, user)["web_url"] == TEAM_URL


def test_team_still_provisioning_after_wait(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [NOT_FOUND],
        }
    )
    result = run(graph, user)

    assert result["status"] == "provisioning" and result["web_url"] == ""
    reads = [p for m, p, _ in graph.calls if m == "GET" and p.startswith(f"/teams/{TEAM_ID}?")]
    assert len(reads) == setup.POLL_ATTEMPTS


def test_next_sign_in_picks_up_provisioned_team_without_creating_again(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="provisioning")
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    assert run(graph, user)["status"] == "ready"
    assert graph.posted("/teams") == []


def test_existing_joined_team_is_adopted_not_duplicated(user):
    joined = FakeResponse(200, {"value": [{"id": TEAM_ID, "displayName": "iso42001ready"}]})
    graph = FakeGraph({("GET", "/me/joinedTeams"): [joined], ("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    result = run(graph, user)
    assert result["status"] == "ready" and result["team_id"] == TEAM_ID
    assert graph.posted("/teams") == []


def test_team_named_before_the_rename_is_adopted(user):
    """Organisations set up as "GAIC.now" keep that team instead of getting a second one."""
    joined = FakeResponse(200, {"value": [{"id": TEAM_ID, "displayName": "GAIC.now"}]})
    graph = FakeGraph({("GET", "/me/joinedTeams"): [joined], ("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    result = run(graph, user)
    assert result["status"] == "ready" and result["team_id"] == TEAM_ID
    assert graph.posted("/teams") == []


def test_colleague_outside_the_team_gets_not_member(user):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=TEAM_ID, status="ready", web_url=DASHBOARD_URL
    )
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [NOT_FOUND]})

    assert run(graph, user)["status"] == "not_member"
    assert graph.posted("/teams") == []


def test_deleted_team_is_created_again(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="deleted-team", status="removed")
    graph = FakeGraph(
        {
            ("GET", "/teams/deleted-team"): [NOT_FOUND],
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
        }
    )
    assert run(graph, user)["status"] == "ready"
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).team_id == TEAM_ID


def test_missing_permission_fails_without_raising(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [FakeResponse(403, {"error": {"code": "Forbidden"}})],
        }
    )
    assert run(graph, user)["status"] == "failed"
    assert "403" in TeamsWorkspace.objects.get(tenant_id=TENANT).error


def test_network_error_never_raises(user):
    def boom(*args, **kwargs):
        raise ConnectionError("graph down")

    assert run(boom, user)["status"] == "failed"


# --- the Teams setup step after Microsoft login -------------------------------------------

CLAIMS = {"oid": OID, "tid": TENANT, "preferred_username": "priya@contoso.com", "name": "Priya S"}


@pytest.fixture(autouse=True)
def ms_settings(settings):
    settings.MICROSOFT_CLIENT_ID = "test-client"
    settings.CORS_ALLOWED_ORIGINS = [FRONTEND]


@pytest.fixture
def msal_app():
    with patch("apps.users.microsoft._msal_app") as factory:
        app = factory.return_value
        app.initiate_auth_code_flow.return_value = {
            "auth_uri": "https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize?x=1",
            "state": "abc",
        }
        app.acquire_token_by_auth_code_flow.return_value = {"id_token_claims": CLAIMS}
        yield app


@pytest.fixture
def ensure():
    with patch("apps.teams_bot.setup.ensure_gaic_team") as ensure:
        ensure.return_value = {
            "status": "ready",
            "team_id": TEAM_ID,
            "team_name": "iso42001ready",
            "web_url": DASHBOARD_URL,
        }
        yield ensure


def sign_in(client):
    client.get("/api/v1/auth/microsoft/login/", {"redirect_uri": FRONTEND})
    return client.get("/api/v1/auth/microsoft/callback/", {"code": "c", "state": "abc"})


def popup_target(response):
    return json.loads(json.dumps(response.context["teams_url"]))


def test_without_a_team_the_popup_continues_to_teams_setup(msal_app, db):
    client = Client()
    res = sign_in(client)
    assert popup_target(res) == "http://testserver/api/v1/auth/microsoft/teams-setup/"

    setup_res = client.get("/api/v1/auth/microsoft/teams-setup/")
    assert setup_res.status_code == 302
    assert setup_res["Location"].startswith("https://login.microsoftonline.com/")
    scopes = msal_app.initiate_auth_code_flow.call_args.args[0]
    assert scopes == setup.ADMIN_SCOPES  # an admin's approval also publishes the app
    assert msal_app.initiate_auth_code_flow.call_args.kwargs["login_hint"] == "priya@contoso.com"


def test_teams_setup_creates_team_and_opens_dashboard(msal_app, ensure, db):
    client = Client()
    sign_in(client)
    client.get("/api/v1/auth/microsoft/teams-setup/")
    msal_app.acquire_token_by_auth_code_flow.return_value = {
        "id_token_claims": CLAIMS,
        "access_token": "graph-token",
    }
    res = client.get("/api/v1/auth/microsoft/callback/", {"code": "c2", "state": "abc"})

    assert res.status_code == 302 and res["Location"] == DASHBOARD_URL
    token, user, tenant = ensure.call_args.args
    assert token == "graph-token" and tenant == TENANT and user.ms_oid == OID
    assert res["Cross-Origin-Opener-Policy"] == "unsafe-none"


def test_teams_setup_refused_shows_message_but_user_stays_signed_in(msal_app, ensure, db):
    client = Client()
    sign_in(client)
    client.get("/api/v1/auth/microsoft/teams-setup/")
    msal_app.acquire_token_by_auth_code_flow.return_value = {"error": "consent_required"}
    client.get("/api/v1/auth/microsoft/callback/", {"error": "consent_required"})  # admin scopes
    client.get("/api/v1/auth/microsoft/teams-setup/")
    res = client.get("/api/v1/auth/microsoft/callback/", {"error": "consent_required"})

    assert res.status_code == 400
    assert "admin" in res.context["message"]
    assert res.context["teams_url"] == f"https://teams.microsoft.com/?tenantId={TENANT}"
    ensure.assert_not_called()


def test_teams_setup_with_another_account_is_refused(msal_app, ensure, db):
    client = Client()
    sign_in(client)
    client.get("/api/v1/auth/microsoft/teams-setup/")
    msal_app.acquire_token_by_auth_code_flow.return_value = {
        "id_token_claims": {**CLAIMS, "oid": "someone-else"},
        "access_token": "graph-token",
    }
    res = client.get("/api/v1/auth/microsoft/callback/", {"code": "c2", "state": "abc"})
    assert res.status_code == 400
    ensure.assert_not_called()


def test_teams_setup_without_a_signed_in_user_goes_to_teams(db):
    res = Client().get("/api/v1/auth/microsoft/teams-setup/")
    assert res.status_code == 302 and res["Location"] == "https://teams.microsoft.com/"


def test_with_a_ready_team_the_popup_opens_it_directly(msal_app, db):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT,
        team_id=TEAM_ID,
        status="ready",
        web_url=DASHBOARD_URL,
        bot_installed=True,
        app_version=app_package.APP_VERSION,
    )
    res = sign_in(Client())
    assert popup_target(res) == DASHBOARD_URL


def test_team_without_the_app_goes_through_setup_to_add_it(msal_app, db):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=TEAM_ID, status="ready", web_url=DASHBOARD_URL
    )
    res = sign_in(Client())
    assert popup_target(res) == "http://testserver/api/v1/auth/microsoft/teams-setup/"


def test_teams_link_opens_dashboard_in_documented_format(db):
    ws = TeamsWorkspace(
        tenant_id=TENANT,
        team_id=TEAM_ID,
        dashboard_channel_id="19:dash@thread.tacv2",
        web_url="https://teams.cloud.microsoft/l/channel/x/ISO42001%20Dashboard",
    )
    assert ws.teams_link() == (
        "https://teams.microsoft.com/l/channel/19%3Adash%40thread.tacv2/ISO42001%20Dashboard"
        f"?groupId={TEAM_ID}&tenantId={TENANT}"
    )
    assert TeamsWorkspace(tenant_id=TENANT, web_url=TEAM_URL).teams_link() == TEAM_URL


# --- publishing the app without the Teams admin center ---------------------------------------


def catalog(version):
    definitions = [{"version": version, "publishingState": "published"}]
    return FakeResponse(200, {"value": [{"id": "catalog-app-1", "appDefinitions": definitions}]})


def installed(version):
    item = {
        "id": "install-1",
        "teamsApp": {"id": "catalog-app-1"},
        "teamsAppDefinition": {"version": version},
    }
    return FakeResponse(200, {"value": [item]})


def publish(graph, user):
    with patch("apps.teams_bot.setup._graph", graph):
        return setup.ensure_gaic_team("token", user, TENANT, publish=True)


def ready_workspace(**fields):
    return TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=TEAM_ID, status="ready", web_url=DASHBOARD_URL, **fields
    )


def test_package_carries_the_current_version():
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(app_package.package())) as zipped:
        manifest = json.loads(zipped.read("manifest.json"))
        assert {"color.png", "outline.png"} <= set(zipped.namelist())
    assert manifest["version"] == app_package.APP_VERSION
    assert app_package.version_key("1.0.10") > app_package.version_key("1.0.9")


def test_admin_scopes_publish_and_install_but_never_create_channels():
    assert "AppCatalog.ReadWrite.All" in setup.ADMIN_SCOPES
    assert "TeamsAppInstallation.ReadWriteSelfForTeam" in setup.ADMIN_SCOPES
    assert "Channel.Create" not in setup.ADMIN_SCOPES


def test_admin_uploads_the_app_when_the_catalog_has_none(user):
    ready_workspace()
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", "/appCatalogs/teamsApps"): [FakeResponse(200, {"value": []})],
            ("POST", "/appCatalogs/teamsApps"): [FakeResponse(201, {"id": "catalog-new"})],
            ("GET", f"/teams/{TEAM_ID}/installedApps"): [FakeResponse(200, {"value": []})],
        }
    )
    publish(graph, user)

    (zipped,) = graph.posted("/appCatalogs/teamsApps")
    assert zipped == app_package.package()
    (body,) = graph.posted(f"/teams/{TEAM_ID}/installedApps")
    assert body["teamsApp@odata.bind"].endswith("/appCatalogs/teamsApps/catalog-new")
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).app_version == app_package.APP_VERSION


def test_admin_updates_an_older_app_and_upgrades_the_team(user):
    ready_workspace(bot_installed=True)
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", "/appCatalogs/teamsApps"): [catalog("1.0.4")],
            ("POST", "/appCatalogs/teamsApps/catalog-app-1/appDefinitions"): [FakeResponse(201)],
            ("GET", f"/teams/{TEAM_ID}/installedApps"): [installed("1.0.4")],
            ("POST", f"/teams/{TEAM_ID}/installedApps/install-1/upgrade"): [FakeResponse(204)],
        }
    )
    publish(graph, user)

    assert len(graph.posted("/appCatalogs/teamsApps/catalog-app-1/appDefinitions")) == 1
    (body,) = graph.posted(f"/teams/{TEAM_ID}/installedApps/install-1/upgrade")
    consented = body["consentedPermissionSet"]["resourceSpecificPermissions"]
    assert {p["permissionValue"] for p in consented} == set(install.RSC_PERMISSIONS)
    assert graph.posted(f"/teams/{TEAM_ID}/installedApps") == []
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).app_version == app_package.APP_VERSION


def test_an_up_to_date_app_is_left_alone(user):
    ready_workspace(bot_installed=True)
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", "/appCatalogs/teamsApps"): [catalog(app_package.APP_VERSION)],
            ("GET", f"/teams/{TEAM_ID}/installedApps"): [installed(app_package.APP_VERSION)],
        }
    )
    publish(graph, user)
    assert [c for c in graph.calls if c[0] == "POST"] == []
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).app_version == app_package.APP_VERSION


def test_upload_refused_without_teams_admin_role_keeps_the_old_app(user):
    ready_workspace(bot_installed=True)
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", "/appCatalogs/teamsApps"): [catalog("1.0.4")],
            ("POST", "/appCatalogs/teamsApps/catalog-app-1/appDefinitions"): [FakeResponse(403)],
            ("GET", f"/teams/{TEAM_ID}/installedApps"): [installed("1.0.4")],
        }
    )
    user.ms_oid = OID
    user.save()
    assert publish(graph, user)["status"] == "ready"
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.app_version == "1.0.4" and ws.app_outdated()
    assert ws.update_tried(OID)  # not sent through setup again for this version


def test_publishing_never_holds_up_the_sign_in(user):
    """Uploading can outlast the web request's time limit, so it runs after the response."""
    ready_workspace(bot_installed=True)
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [TEAM]})
    with patch("apps.teams_bot.setup._in_background") as later:
        assert publish(graph, user)["status"] == "ready"
    fn, *args = later.call_args.args
    assert fn is setup._publish_in_background and args == ["token", user, TENANT]
    assert not [p for m, p, _ in graph.calls if p.startswith("/appCatalogs")]


def test_without_publish_the_catalog_is_never_written(user):
    ready_workspace()
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", "/appCatalogs/teamsApps"): [catalog("1.0.4")],
        }
    )
    run(graph, user)
    assert not [p for m, p, _ in graph.calls if m == "POST" and p.startswith("/appCatalogs")]
    assert len(graph.posted(f"/teams/{TEAM_ID}/installedApps")) == 1


def test_an_out_of_date_app_sends_the_popup_through_setup(msal_app, db):
    ready_workspace(bot_installed=True, app_version="1.0.4")
    assert popup_target(sign_in(Client())).endswith("/auth/microsoft/teams-setup/")


def test_someone_who_already_tried_the_update_goes_straight_to_teams(msal_app, db):
    ws = ready_workspace(bot_installed=True, app_version="1.0.4")
    ws.mark_update_tried(OID)
    assert popup_target(sign_in(Client())) == DASHBOARD_URL


def test_not_an_admin_falls_back_to_basic_scopes(msal_app, ensure, db):
    ready_workspace()
    client = Client()
    sign_in(client)
    client.get("/api/v1/auth/microsoft/teams-setup/")
    msal_app.acquire_token_by_auth_code_flow.return_value = {"error": "access_denied"}
    res = client.get("/api/v1/auth/microsoft/callback/", {"error": "access_denied"})
    assert res.status_code == 302 and res["Location"] == "/api/v1/auth/microsoft/teams-setup/"
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).update_tried(OID)

    client.get("/api/v1/auth/microsoft/teams-setup/")
    assert msal_app.initiate_auth_code_flow.call_args.args[0] == setup.SCOPES
    msal_app.acquire_token_by_auth_code_flow.return_value = {
        "id_token_claims": CLAIMS,
        "access_token": "graph-token",
    }
    res = client.get("/api/v1/auth/microsoft/callback/", {"code": "c3", "state": "abc"})
    assert ensure.call_args.kwargs == {"publish": False}
    # The app is still not in the team: the page gives the link to send an admin.
    assert res.status_code == 200
    consent = res.context["consent_url"]
    assert consent.startswith(f"https://login.microsoftonline.com/{TENANT}/v2.0/adminconsent?")
    assert "graph.microsoft.com%2F.default" in consent and "state=admin-consent" in consent


def test_admin_setup_publishes(msal_app, ensure, app_graph, db):
    client = Client()
    sign_in(client)
    client.get("/api/v1/auth/microsoft/teams-setup/")
    msal_app.acquire_token_by_auth_code_flow.return_value = {
        "id_token_claims": CLAIMS,
        "access_token": "graph-token",
    }
    ready_workspace()  # the app is not in the team yet: still straight to Teams
    res = client.get("/api/v1/auth/microsoft/callback/", {"code": "c2", "state": "abc"})
    assert ensure.call_args.kwargs == {"publish": True}
    assert res.status_code == 302 and res["Location"] == DASHBOARD_URL


def test_admin_approval_lets_everyone_try_the_update_again(db):
    ws = ready_workspace(bot_installed=True, app_version="1.0.4")
    ws.mark_update_tried(OID)
    res = Client().get(
        "/api/v1/auth/microsoft/callback/",
        {"admin_consent": "True", "tenant": TENANT, "state": "admin-consent"},
    )
    assert res.status_code == 200 and res.context["approved"]
    assert not TeamsWorkspace.objects.get(tenant_id=TENANT).update_tried(OID)


def test_admin_approval_declined_changes_nothing(db):
    ws = ready_workspace(bot_installed=True, app_version="1.0.4")
    ws.mark_update_tried(OID)
    res = Client().get(
        "/api/v1/auth/microsoft/callback/",
        {"error": "access_denied", "tenant": TENANT, "state": "admin-consent"},
    )
    assert res.status_code == 400
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).update_tried(OID)


# --- everyone who signs in is added to the team (no join requests) -------------------------

MEMBER_OID = "bbbbbbbb-0000-0000-0000-000000000002"


class FakeAppGraph:
    """bot_api.graph: the app's own Graph calls for one tenant."""

    def __init__(self, members=(), post=201):
        self.members, self.post, self.calls = list(members), post, []

    def __call__(self, method, path, tenant_id, **kwargs):
        self.calls.append((method, path, kwargs.get("json")))
        if method == "GET":
            return FakeResponse(200, {"value": self.members})
        return FakeResponse(self.post)


@pytest.fixture
def app_graph(no_app_permissions):
    no_app_permissions.return_value = {setup.MEMBER_PERMISSION}
    graph = FakeAppGraph()
    with patch("apps.teams_bot.bot_api.graph", graph):
        yield graph


def test_a_new_person_is_added_to_the_team_as_a_member(db, app_graph):
    ws = ready_workspace()
    assert setup.join_team(ws, MEMBER_OID) == "added"
    method, path, body = app_graph.calls[-1]
    assert (method, path) == ("POST", f"/teams/{TEAM_ID}/members")
    assert body["roles"] == [] and body["user@odata.bind"].endswith(f"/users('{MEMBER_OID}')")
    lookup = app_graph.calls[0][1]
    assert lookup.startswith(f"/teams/{TEAM_ID}/members?$filter=") and MEMBER_OID in lookup


def test_someone_already_in_the_team_is_left_as_they_are(db, app_graph):
    app_graph.members = [{"id": "m-1", "roles": ["owner"]}]
    assert setup.join_team(ready_workspace(), MEMBER_OID) == "member"
    assert [c for c in app_graph.calls if c[0] == "POST"] == []  # an owner stays an owner


def test_without_the_admin_grant_nobody_is_added(db, no_app_permissions):
    with patch("apps.teams_bot.bot_api.graph") as graph:
        assert setup.join_team(ready_workspace(), MEMBER_OID) == "no_permission"
    graph.assert_not_called()
    # Looked again with a new token, in case the admin approved a moment ago.
    assert no_app_permissions.call_args.kwargs == {"fresh": True}


def test_only_a_real_account_id_is_ever_used(db, app_graph):
    assert setup.join_team(ready_workspace(), "x') or true or ('") == "failed"
    assert app_graph.calls == []


def test_a_refused_add_never_breaks_sign_in(db, app_graph):
    app_graph.post = 403
    assert setup.join_team(ready_workspace(), MEMBER_OID) == "failed"


def test_sign_in_adds_the_person_before_teams_opens(msal_app, app_graph, db):
    ready_workspace(bot_installed=True, app_version=app_package.APP_VERSION)
    res = sign_in(Client())
    assert popup_target(res) == DASHBOARD_URL
    assert ("POST", f"/teams/{TEAM_ID}/members") in [(m, p) for m, p, _ in app_graph.calls]
    assert f"/users('{OID}')" in app_graph.calls[-1][2]["user@odata.bind"]


def test_admin_without_the_member_grant_is_sent_to_approve_it(msal_app, ensure, db):
    ready_workspace()
    client = Client()
    sign_in(client)
    client.get("/api/v1/auth/microsoft/teams-setup/")
    msal_app.acquire_token_by_auth_code_flow.return_value = {
        "id_token_claims": CLAIMS,
        "access_token": "graph-token",
    }
    res = client.get("/api/v1/auth/microsoft/callback/", {"code": "c2", "state": "abc"})
    assert res.status_code == 302
    assert res["Location"].startswith(
        f"https://login.microsoftonline.com/{TENANT}/v2.0/adminconsent?"
    )
    assert "graph.microsoft.com%2F.default" in res["Location"]


def test_after_approval_the_admin_can_open_the_dashboard(db):
    ready_workspace(dashboard_channel_id="19:dash@thread.tacv2")
    res = Client().get(
        "/api/v1/auth/microsoft/callback/",
        {"admin_consent": "True", "tenant": TENANT, "state": "admin-consent"},
    )
    assert res.context["teams_url"].startswith("https://teams.microsoft.com/l/channel/")
