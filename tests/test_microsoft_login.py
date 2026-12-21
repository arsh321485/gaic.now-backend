import json
from unittest.mock import patch

import pytest
from django.test import Client

from apps.teams_bot.models import TeamsWorkspace
from apps.users.models import User

FRONTEND = "http://localhost:5173"
TENANT = "11111111-2222-3333-4444-555555555555"
CLAIMS = {
    "oid": "aaaaaaaa-0000-0000-0000-000000000001",
    "tid": TENANT,
    "preferred_username": "Priya@Contoso.com",
    "name": "Priya Sharma",
}


@pytest.fixture(autouse=True)
def ms_settings(settings):
    settings.MICROSOFT_CLIENT_ID = "test-client"
    settings.MICROSOFT_CLIENT_SECRET = "test-secret"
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


def payload(response):
    # Round-trip through JSON: that's what the frontend actually receives.
    return json.loads(json.dumps(response.context["payload"]))


def sign_in(client):
    res = client.get("/api/v1/auth/microsoft/login/", {"redirect_uri": FRONTEND})
    assert res.status_code == 302
    return client.get("/api/v1/auth/microsoft/callback/", {"code": "c", "state": "abc"})


def test_login_redirects_to_microsoft(msal_app, db):
    res = Client().get("/api/v1/auth/microsoft/login/", {"redirect_uri": FRONTEND + "/login"})
    assert res.status_code == 302
    assert res["Location"].startswith("https://login.microsoftonline.com/")


@pytest.mark.parametrize("redirect", ["", "https://evil.example.com", "javascript:alert(1)"])
def test_login_rejects_unknown_redirect(msal_app, redirect):
    res = Client().get("/api/v1/auth/microsoft/login/", {"redirect_uri": redirect})
    assert res.status_code == 400
    msal_app.initiate_auth_code_flow.assert_not_called()


def test_login_not_configured(settings):
    settings.MICROSOFT_CLIENT_ID = ""
    res = Client().get("/api/v1/auth/microsoft/login/", {"redirect_uri": FRONTEND})
    assert res.status_code == 503


def test_first_sign_in_creates_user_and_opens_teams(msal_app, db):
    res = sign_in(Client())
    assert res.status_code == 200

    data = payload(res)
    assert data["success"] is True
    assert data["is_new_user"] is True
    assert data["tokens"]["access"] and data["tokens"]["refresh"]
    assert data["teams_url"] == f"https://teams.microsoft.com/?tenantId={TENANT}"
    assert res.context["frontend_origin"] == FRONTEND

    user = User.objects.get(ms_oid=CLAIMS["oid"])
    assert user.email == "priya@contoso.com"
    assert user.first_name == "Priya" and user.last_name == "Sharma"
    assert user.login_provider == "microsoft"
    assert not user.has_usable_password()


def test_sign_in_only_asks_for_scopes_users_can_approve(msal_app, db):
    # Anything beyond these needs an admin in many organizations.
    Client().get("/api/v1/auth/microsoft/login/", {"redirect_uri": FRONTEND})
    scopes = msal_app.initiate_auth_code_flow.call_args.args[0]
    assert set(scopes) <= {"User.Read", "email"}


def test_sign_in_without_teams_app_reports_not_installed(msal_app, db):
    data = payload(sign_in(Client()))
    assert data["teams_team"] == {"status": "not_installed", "team_id": "", "team_name": ""}
    assert data["teams_url"] == f"https://teams.microsoft.com/?tenantId={TENANT}"


def test_sign_in_opens_gaic_dashboard_once_the_teams_app_set_it_up(msal_app, db):
    dashboard = (
        "https://teams.microsoft.com/l/channel/19%3Adash%40thread.tacv2/ISO42001%20Dashboard"
    )
    TeamsWorkspace.objects.create(
        tenant_id=TENANT,
        team_id="team-1",
        team_name="iso42001ready",
        status="ready",
        web_url=dashboard,
    )
    data = payload(sign_in(Client()))
    assert data["teams_url"] == dashboard
    assert data["teams_team"] == {
        "status": "ready",
        "team_id": "team-1",
        "team_name": "iso42001ready",
    }


def test_sign_in_ignores_a_removed_teams_app(msal_app, db):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id="team-1", status="removed", web_url="https://t/old"
    )
    data = payload(sign_in(Client()))
    assert data["teams_url"] == f"https://teams.microsoft.com/?tenantId={TENANT}"
    assert data["teams_team"]["status"] == "removed"


def test_second_sign_in_finds_same_user(msal_app, db):
    sign_in(Client())
    data = payload(sign_in(Client()))
    assert data["success"] is True
    assert data["is_new_user"] is False
    assert User.objects.filter(ms_oid=CLAIMS["oid"]).count() == 1


def test_access_token_works_on_api(msal_app, db):
    token = payload(sign_in(Client()))["tokens"]["access"]
    from rest_framework.test import APIClient

    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    me = api.get("/api/v1/auth/me/").json()
    assert me["email"] == "priya@contoso.com"
    assert me["login_provider"] == "microsoft"


def test_existing_password_account_is_not_taken_over(msal_app, db):
    User.objects.create_user("priya", email="priya@contoso.com", password="S3cure!pass42")
    res = sign_in(Client())
    assert res.status_code == 400
    assert "already exists" in payload(res)["error"]
    assert not User.objects.filter(ms_oid=CLAIMS["oid"]).exists()


def test_callback_without_session_fails(msal_app, db):
    res = Client().get("/api/v1/auth/microsoft/callback/", {"code": "c", "state": "abc"})
    assert res.status_code == 400
    assert payload(res)["success"] is False
    msal_app.acquire_token_by_auth_code_flow.assert_not_called()


def test_cancelled_sign_in(msal_app, db):
    msal_app.acquire_token_by_auth_code_flow.return_value = {"error": "access_denied"}
    res = sign_in(Client())
    assert res.status_code == 400
    assert payload(res)["error"] == "Microsoft sign-in was cancelled."


def test_popup_keeps_its_opener(msal_app, db):
    # COOP "same-origin" (Django's default) nulls window.opener in the popup,
    # which silently breaks postMessage and the Teams redirect in real browsers.
    client = Client()
    login = client.get("/api/v1/auth/microsoft/login/", {"redirect_uri": FRONTEND})
    assert login["Cross-Origin-Opener-Policy"] == "unsafe-none"
    ok = client.get("/api/v1/auth/microsoft/callback/", {"code": "c", "state": "abc"})
    assert ok["Cross-Origin-Opener-Policy"] == "unsafe-none"
    err = Client().get("/api/v1/auth/microsoft/callback/", {"code": "c", "state": "abc"})
    assert err["Cross-Origin-Opener-Policy"] == "unsafe-none"
    # The rest of the API keeps Django's safer default.
    assert Client().get("/api/v1/health/")["Cross-Origin-Opener-Policy"] == "same-origin"


def test_tokens_are_not_leaked_into_html_unescaped(msal_app, db):
    claims = {**CLAIMS, "name": "</script><script>alert(1)</script>"}
    msal_app.acquire_token_by_auth_code_flow.return_value = {"id_token_claims": claims}
    html = sign_in(Client()).content.decode()
    assert "<script>alert(1)" not in html
