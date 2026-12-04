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

    # Skip the large icon-only text blocks (🎉, ⭐, row icons).
    return next(text for text in walk(card["body"]) if len(text) > 3)


def texts(card):
    return json.dumps(card["body"], ensure_ascii=False)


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
        plan="pro",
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
    assert "Pro trial" in texts(two) and "free for 14 days" not in texts(two)

    three = screen_three()
    assert title(three) == "Try gaic.now as your team would"
    # No chat-app or regions questions on screen 3: only plan and organisation.
    assert [b["id"] for b in three["body"] if "id" in b] == ["plan", "org", "agree"]
    assert "Where does your team chat?" not in texts(three)
    assert "Where do you build" not in texts(three)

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
    signup = saved["signup"]
    assert signup["regions"] == ["cn", "in"] and signup["plan"] == "pro"
    assert signup["org"] == "Northwind Group" and signup["platform"] == "teams"
    assert signup["email"] == "priya@contoso.com"
    assert saved["accepted"]["name"] == "Priya Sharma" and saved["accepted"]["at"]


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
        plan="free",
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


def value_of(card, input_id):
    return next(b for b in card["body"] if b.get("id") == input_id)["value"]


def test_start_opens_setup_one_prefilled_from_sign_up(db):
    six = press(press(screen_four(), "Accept"), "🚀 Start")
    assert "setup · 1 of 2" in texts(six)
    assert value_of(six, "org") == "Northwind Group"
    assert value_of(six, "regions") == "cn,in"
    assert value_of(six, "hq") == "cn"
    assert value_of(six, "sector") == "technology" and value_of(six, "size") == "50-249"
    assert [a["title"] for a in six["actions"]] == ["Next ➡️"]


def setup_two():
    six = press(press(screen_four(), "Accept"), "🚀 Start")
    return press(
        six,
        "Next ➡️",
        org="Northwind Group",
        sector="financial",
        size="250-999",
        hq="cn",
        regions="cn,eu",
    )


def test_setup_two_lists_laws_for_the_chosen_regions(db):
    seven = setup_two()
    assert "setup · 2 of 2" in texts(seven)
    laws = next(b for b in seven["body"] if b.get("id") == "laws")
    assert [c["title"] for c in laws["choices"]] == [
        "EU · European Union AI rules",
        "CN · China AI rules",
    ]
    assert value_of(seven, "standards") == "iso42001"
    assert value_of(seven, "owner") == "Head of Legal & Compliance"
    assert value_of(seven, "approver") == "board" and value_of(seven, "iso_months") == "24"


def test_create_my_policy_saves_setup_and_shows_pro_card(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    eight = press(
        setup_two(),
        "Create my policy 📜",
        laws="cn",
        standards="iso42001,nist-ai-rmf",
        owner="Chief Risk Officer",
        approver="leadership",
        report_to="Audit Committee",
        chair="CEO",
        effective="1 March 2027",
        iso_months="18",
        entities="Northwind China, China, software",
        tools="m365-copilot,claude,not-a-tool",
        other_tools="Perplexity",
    )
    assert title(eight) == "Your policy is written. Pro makes it happen."
    assert "Northwind Group to register every AI system" in texts(eight)
    assert texts(eight).count("**1**") == 1 and "**8**" in texts(eight)
    assert [a["title"] for a in eight["actions"]] == [
        "🚀 Start 14-day Pro trial",
        "⭐ Compare plans",
    ]

    setup = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["setup"]
    assert setup["org"] == "Northwind Group" and setup["sector"] == "financial"
    assert setup["regions"] == ["cn", "eu"] and setup["laws"] == ["cn"]
    assert setup["standards"] == ["iso42001", "nist-ai-rmf"]
    assert setup["owner"] == "Chief Risk Officer" and setup["approver"] == "leadership"
    assert setup["iso_months"] == "18" and setup["tools"] == ["m365-copilot", "claude"]
    assert setup["other_tools"] == "Perplexity"


def test_policy_needs_an_owner_and_something_to_cover(db):
    seven = setup_two()
    again = press(seven, "Create my policy 📜", laws="", standards="", owner="X")
    assert "Pick at least one law or standard" in texts(again)
    again = press(seven, "Create my policy 📜", laws="cn", standards="", owner=" ")
    assert "Enter the policy owner." in texts(again)


def test_use_defaults_skips_the_forms(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    eight = press(press(screen_four(), "Accept"), "⏩ Use defaults")
    assert title(eight) == "Your policy is written. Pro makes it happen."

    saved = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding
    assert saved["policy_created"]["used_defaults"] is True
    assert saved["setup"]["owner"] == "Head of Legal & Compliance"
    assert saved["setup"]["laws"] == ["cn", "in"]
    assert saved["signup"]["org"] == "Northwind Group"  # earlier answers are kept


def test_pro_trial_request_is_recorded_once(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    eight = press(press(screen_four(), "Accept"), "⏩ Use defaults")
    after = press(eight, "🚀 Start 14-day Pro trial")

    assert "Pro trial request is in" in texts(after)
    assert [a["title"] for a in after["actions"]] == ["⭐ Compare plans"]
    trial = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["pro_trial"]
    assert trial["name"] == "Priya Sharma" and trial["requested_at"]


def test_unknown_regions_are_ignored(db):
    three = press(
        screen_two(db),
        "Continue to Microsoft Teams",
        regions="cn,xx,<script>",
        plan="free",
        agree="true",
    )
    # Screen 3 has no regions input; going back shows what screen 2 kept.
    two_again = press(three, "← Back")
    regions = next(b for b in two_again["body"] if b.get("id") == "regions")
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
