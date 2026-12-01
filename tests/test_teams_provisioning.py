from unittest.mock import patch

import pytest

from apps.teams_bot import provisioning
from apps.teams_bot.models import TeamsWorkspace
from apps.users.models import User

TENANT = "11111111-2222-3333-4444-555555555555"
TEAM_ID = "aaaa1111-0000-0000-0000-000000000001"
WEB_URL = "https://teams.microsoft.com/l/team/19%3Aabc%40thread.tacv2/conversations?groupId=x"


class FakeResponse:
    def __init__(self, status_code, body=None, headers=None):
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}
        self.text = str(self._body)

    def json(self):
        return self._body


class FakeGraph:
    """Routes (method, path prefix) to queued responses and records every call."""

    def __init__(self, routes):
        self.routes = {key: list(responses) for key, responses in routes.items()}
        self.calls = []

    def __call__(self, method, path, token, **kwargs):
        self.calls.append((method, path, kwargs.get("json")))
        for (m, prefix), responses in self.routes.items():
            if m == method and path.startswith(prefix):
                return responses.pop(0) if len(responses) > 1 else responses[0]
        raise AssertionError(f"unexpected Graph call {method} {path}")

    def count(self, method, prefix):
        return sum(1 for m, p, _ in self.calls if m == method and p.startswith(prefix))


TEAM = FakeResponse(200, {"id": TEAM_ID, "displayName": "GAIC.now", "webUrl": WEB_URL})
NOT_FOUND = FakeResponse(404)
NO_TEAMS = FakeResponse(200, {"value": []})
CREATED = FakeResponse(202, headers={"Content-Location": f"/teams('{TEAM_ID}')"})


@pytest.fixture
def user(db):
    return User.objects.create_user("priya@contoso.com", email="priya@contoso.com")


@pytest.fixture(autouse=True)
def no_sleep():
    with patch("apps.teams_bot.provisioning.time.sleep"):
        yield


def run(graph, user):
    with patch("apps.teams_bot.provisioning._graph", graph):
        return provisioning.ensure_gaic_team("token", user, TENANT)


def test_creates_team_and_waits_until_ready(user):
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
        "team_name": "GAIC.now",
        "web_url": WEB_URL,
    }
    body = graph.calls[1][2]
    assert body["displayName"] == "GAIC.now"
    assert body["template@odata.bind"].endswith("teamsTemplates('standard')")
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "ready" and ws.web_url == WEB_URL and ws.created_by == user


def test_team_still_provisioning_after_wait(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [NOT_FOUND],
        }
    )
    result = run(graph, user)

    assert result["status"] == "provisioning"
    assert result["web_url"] == ""
    assert graph.count("GET", f"/teams/{TEAM_ID}") == provisioning.POLL_ATTEMPTS
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).team_id == TEAM_ID


def test_next_login_picks_up_provisioned_team_without_creating_again(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="provisioning")
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    assert run(graph, user)["status"] == "ready"
    assert graph.count("POST", "/teams") == 0


def test_existing_joined_team_is_adopted_not_duplicated(user):
    joined = FakeResponse(200, {"value": [{"id": TEAM_ID, "displayName": "gaic.now"}]})
    graph = FakeGraph({("GET", "/me/joinedTeams"): [joined], ("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    result = run(graph, user)
    assert result["status"] == "ready" and result["team_id"] == TEAM_ID
    assert graph.count("POST", "/teams") == 0


def test_colleague_outside_the_team_gets_not_member(user):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=TEAM_ID, status="ready", web_url=WEB_URL
    )
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [NOT_FOUND]})

    result = run(graph, user)
    assert result["status"] == "not_member"
    assert graph.count("POST", "/teams") == 0


def test_missing_permission_fails_without_raising(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [FakeResponse(403, {"error": {"code": "Forbidden"}})],
        }
    )
    result = run(graph, user)

    assert result["status"] == "failed"
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "failed" and "403" in ws.error


def test_failed_attempt_is_retried_on_next_login(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, status="failed", error="403")
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
        }
    )
    assert run(graph, user)["status"] == "ready"
    assert TeamsWorkspace.objects.filter(tenant_id=TENANT).count() == 1


def test_network_error_never_breaks_login(user):
    def boom(*args, **kwargs):
        raise ConnectionError("graph down")

    result = run(boom, user)
    assert result["status"] == "failed"
    assert result["web_url"] == ""
