from unittest.mock import patch

import pytest

from apps.teams_bot import provisioning
from apps.teams_bot.models import TeamsWorkspace
from apps.users.models import User

TENANT = "11111111-2222-3333-4444-555555555555"
TEAM_ID = "aaaa1111-0000-0000-0000-000000000001"
TEAM_URL = "https://teams.microsoft.com/l/team/19%3Aabc%40thread.tacv2/conversations?groupId=x"
DASHBOARD_ID = "19:dash@thread.tacv2"
DASHBOARD_URL = "https://teams.microsoft.com/l/channel/19%3Adash%40thread.tacv2/GAIC%20Dashboard"
CHANNEL_NAMES = [name for name, _ in provisioning.CHANNELS]


class FakeResponse:
    def __init__(self, status_code, body=None, headers=None):
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}
        self.text = str(self._body)

    def json(self):
        return self._body


def channel(name):
    if name == provisioning.DASHBOARD_CHANNEL:
        return {"id": DASHBOARD_ID, "displayName": name, "webUrl": DASHBOARD_URL}
    return {"id": f"19:{name}@thread.tacv2", "displayName": name, "webUrl": f"https://t/{name}"}


def channel_list(names):
    return FakeResponse(200, {"value": [channel(n) for n in names]})


class FakeGraph:
    """
    Routes (method, path prefix) to queued responses (the longest matching
    prefix wins) and records every call. The team's channel list defaults to
    all GAIC channels already existing; channel creation echoes the channel.
    """

    def __init__(self, routes):
        self.routes = {
            ("GET", f"/teams/{TEAM_ID}/channels"): [channel_list(["General", *CHANNEL_NAMES])],
            **{key: list(responses) for key, responses in routes.items()},
        }
        self.calls = []

    def __call__(self, method, path, token, **kwargs):
        body = kwargs.get("json")
        self.calls.append((method, path, body))
        if (
            method == "POST"
            and path == f"/teams/{TEAM_ID}/channels"
            and (("POST", path) not in self.routes)
        ):
            return FakeResponse(201, channel(body["displayName"]))
        matches = [k for k in self.routes if k[0] == method and path.startswith(k[1])]
        if not matches:
            raise AssertionError(f"unexpected Graph call {method} {path}")
        responses = self.routes[max(matches, key=lambda k: len(k[1]))]
        return responses.pop(0) if len(responses) > 1 else responses[0]

    def posted(self, path):
        return [body for m, p, body in self.calls if m == "POST" and p == path]


TEAM = FakeResponse(200, {"id": TEAM_ID, "displayName": "GAIC.now", "webUrl": TEAM_URL})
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


def test_creates_team_with_channels_and_opens_dashboard(user):
    graph = FakeGraph(
        {
            ("GET", "/me/joinedTeams"): [NO_TEAMS],
            ("POST", "/teams"): [CREATED],
            ("GET", f"/teams/{TEAM_ID}"): [NOT_FOUND, NOT_FOUND, TEAM],
            ("GET", f"/teams/{TEAM_ID}/channels"): [channel_list(["General"])],
        }
    )
    result = run(graph, user)

    assert result == {
        "status": "ready",
        "team_id": TEAM_ID,
        "team_name": "GAIC.now",
        "web_url": DASHBOARD_URL,
    }
    (team_body,) = graph.posted("/teams")
    assert team_body["displayName"] == "GAIC.now"
    assert team_body["template@odata.bind"].endswith("teamsTemplates('standard')")
    created = [b["displayName"] for b in graph.posted(f"/teams/{TEAM_ID}/channels")]
    assert created == ["GAIC Dashboard", "GAIC Governance", "GAIC Alerts", "GAIC Reports"]
    ws = TeamsWorkspace.objects.get(tenant_id=TENANT)
    assert ws.status == "ready" and ws.created_by == user
    assert ws.web_url == DASHBOARD_URL and ws.dashboard_channel_id == DASHBOARD_ID


def test_existing_team_only_gets_missing_channels(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="ready")
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", f"/teams/{TEAM_ID}/channels"): [
                channel_list(["General", "gaic alerts", "GAIC Dashboard"])
            ],
        }
    )
    result = run(graph, user)

    created = [b["displayName"] for b in graph.posted(f"/teams/{TEAM_ID}/channels")]
    assert created == ["GAIC Governance", "GAIC Reports"]
    assert result["web_url"] == DASHBOARD_URL
    assert graph.posted("/teams") == []


def test_all_channels_present_creates_nothing(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="ready")
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    assert run(graph, user)["web_url"] == DASHBOARD_URL
    assert graph.posted(f"/teams/{TEAM_ID}/channels") == []


def test_channel_problems_fall_back_to_the_team(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="ready")
    graph = FakeGraph(
        {
            ("GET", f"/teams/{TEAM_ID}"): [TEAM],
            ("GET", f"/teams/{TEAM_ID}/channels"): [channel_list(["General"])],
            ("POST", f"/teams/{TEAM_ID}/channels"): [FakeResponse(403)],
        }
    )
    result = run(graph, user)

    assert result["status"] == "ready"
    assert result["web_url"] == TEAM_URL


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
    reads = [p for m, p, _ in graph.calls if m == "GET" and p.startswith(f"/teams/{TEAM_ID}?")]
    assert len(reads) == provisioning.POLL_ATTEMPTS
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).team_id == TEAM_ID


def test_next_login_picks_up_provisioned_team_without_creating_again(user):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id=TEAM_ID, status="provisioning")
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    assert run(graph, user)["status"] == "ready"
    assert graph.posted("/teams") == []


def test_existing_joined_team_is_adopted_not_duplicated(user):
    joined = FakeResponse(200, {"value": [{"id": TEAM_ID, "displayName": "gaic.now"}]})
    graph = FakeGraph({("GET", "/me/joinedTeams"): [joined], ("GET", f"/teams/{TEAM_ID}"): [TEAM]})

    result = run(graph, user)
    assert result["status"] == "ready" and result["team_id"] == TEAM_ID
    assert graph.posted("/teams") == []


def test_colleague_outside_the_team_gets_not_member(user):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT, team_id=TEAM_ID, status="ready", web_url=DASHBOARD_URL
    )
    graph = FakeGraph({("GET", f"/teams/{TEAM_ID}"): [NOT_FOUND]})

    result = run(graph, user)
    assert result["status"] == "not_member"
    assert graph.posted("/teams") == []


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
