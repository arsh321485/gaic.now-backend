import json
from unittest.mock import patch

import pytest
from django.test import Client

from apps.teams_bot import onboarding
from apps.teams_bot.models import TeamsWorkspace

URL = "/api/v1/teams/bot/messages/"
TENANT = "11111111-2222-3333-4444-555555555555"
SERVICE = "https://smba.trafficmanager.net/in/"


@pytest.fixture(autouse=True)
def trusted(settings):
    settings.MICROSOFT_CLIENT_ID = "test-client"
    with patch("apps.teams_bot.views.verify_request", return_value={}):
        yield


def press(card, title, **inputs):
    """Press a button on `card` (sending `inputs`) and return the card Teams shows next."""
    action = next(a for a in card["actions"] if a["title"] == title)
    data = {**action["data"]}
    if action.get("associatedInputs") != "none":
        data.update(inputs)
    activity = {
        "type": "invoke",
        "name": "adaptiveCard/action",
        "from": {"id": "29:x", "name": "Priya Sharma", "aadObjectId": "aad-1"},
        "channelData": {"tenant": {"id": TENANT}},
        "value": {"action": {"type": "Action.Execute", "verb": action["verb"], "data": data}},
    }
    res = Client().post(URL, json.dumps(activity), content_type="application/json")
    assert res.status_code == 200
    body = res.json()
    assert body["statusCode"] == 200
    assert body["type"] == "application/vnd.microsoft.card.adaptive"
    return body["value"]


def title(card):
    """The card's large heading, wherever it sits (screen 5 puts it in a column)."""

    def walk(items):
        for item in items:
            if item.get("type") == "TextBlock" and item.get("size") == "Large":
                yield item["text"]
            for key in ("items", "columns"):
                yield from walk(item.get(key, []))

    return next(text for text in walk(card["body"]) if not text.startswith(("🎉", "🗂", "📨")))


def texts(card):
    return json.dumps(card["body"])


def screen_two(db):
    return press(onboarding.first_card(), "Looks good")


def screen_three():
    two = press(onboarding.first_card(), "Looks good")
    return press(
        two,
        "Continue to Microsoft Teams",
        regions="cn,in",
        plan="pro",
        email="priya@contoso.com",
        agree="true",
    )


def screen_four():
    return press(
        screen_three(),
        "Add to Microsoft Teams →",
        platform="teams",
        plan="pro",
        regions="cn,in",
        org="Northwind Group",
        agree="true",
    )


def test_screen_one_explains_permissions_with_dashboard_only():
    card = onboarding.first_card()
    assert title(card) == "What gaic.now will be able to do"
    assert "Create the GAIC Dashboard channel" in texts(card)
    assert "GAIC Alerts" not in texts(card)
    assert [a["title"] for a in card["actions"]] == ["Looks good"]


def test_full_flow_one_to_five_and_saves_answers(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")

    two = screen_two(db)
    assert title(two) == "Where do you build, sell or use AI?"

    three = screen_three()
    assert title(three) == "Try gaic.now as your team would"
    regions = next(b for b in three["body"] if b.get("id") == "regions")
    assert regions["value"] == "cn,in"  # carried over from screen 2

    four = screen_four()
    assert title(four) == "gaic.now is asking to join Northwind Group"
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding == {}  # nothing saved yet

    five = press(four, "Accept")
    assert title(five) == "gaic.now is installed"
    assert "Hi **Priya Sharma**!" in texts(five)
    assert "CN China, IN India" in texts(five)
    assert "Pro trial" in texts(five)
    assert [a["title"] for a in five["actions"]] == ["🚀 Start", "⏩ Use defaults"]

    saved = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding
    assert saved["regions"] == ["cn", "in"] and saved["plan"] == "pro"
    assert saved["org"] == "Northwind Group" and saved["platform"] == "teams"
    assert saved["email"] == "priya@contoso.com"
    assert saved["accepted_by"] == "Priya Sharma" and saved["accepted_at"]


def test_screen_two_needs_a_region_and_the_terms(db):
    two = screen_two(db)
    again = press(two, "Continue to Microsoft Teams", regions="", plan="free", agree="true")
    assert title(again) == "Where do you build, sell or use AI?"
    assert "Pick at least one region." in texts(again)

    again = press(two, "Continue to Microsoft Teams", regions="eu", plan="free", agree="false")
    assert "Please accept the terms to continue." in texts(again)


def test_screen_three_needs_organisation_name(db):
    again = press(
        screen_three(),
        "Add to Microsoft Teams →",
        platform="teams",
        plan="free",
        regions="cn",
        org="  ",
        agree="true",
    )
    assert title(again) == "Try gaic.now as your team would"
    assert "Enter your organisation name." in texts(again)


def test_back_and_cancel_go_to_the_previous_screen(db):
    assert title(press(screen_two(db), "← Back")) == "What gaic.now will be able to do"
    four = screen_four()
    back = press(four, "Cancel")
    assert title(back) == "Try gaic.now as your team would"
    org = next(b for b in back["body"] if b.get("id") == "org")
    assert org["value"] == "Northwind Group"


def test_start_and_use_defaults_are_recorded(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    five = press(screen_four(), "Accept")

    after = press(five, "🚀 Start")
    assert title(after) == "gaic.now is installed" and "Got it" in texts(after)
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["next"] == "setup"

    press(five, "⏩ Use defaults")
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["next"] == "setup finish"


def test_unknown_regions_are_ignored(db):
    three = press(
        screen_two(db),
        "Continue to Microsoft Teams",
        regions="cn,xx,<script>",
        plan="free",
        agree="true",
    )
    regions = next(b for b in three["body"] if b.get("id") == "regions")
    assert regions["value"] == "cn"


@pytest.mark.parametrize("text", ["setup", "<at>gaic.now</at> setup", "Start"])
def test_setup_message_posts_the_first_card(db, text):
    activity = {
        "type": "message",
        "id": "act-1",
        "text": text,
        "serviceUrl": SERVICE,
        "conversation": {"id": "19:dash@thread.tacv2"},
    }
    with patch("apps.teams_bot.bot_api.reply") as reply:
        Client().post(URL, json.dumps(activity), content_type="application/json")
    card = reply.call_args.args[2]["attachments"][0]["content"]
    assert title(card) == "What gaic.now will be able to do"
