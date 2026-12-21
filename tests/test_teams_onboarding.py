import json
import re
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from apps.teams_bot import onboarding, store
from apps.teams_bot.models import TeamsSignup, TeamsWorkspace

URL = "/api/v1/teams/bot/messages/"
TENANT = "11111111-2222-3333-4444-555555555555"
SERVICE = "https://smba.trafficmanager.net/in/"


def stored():
    """Everything saved for the organisation: onboarding with systems, evidence and people."""
    return store.workspace_data(TENANT)


@pytest.fixture(autouse=True)
def fresh_reads():
    """Each test reads the database afresh (cards keep what they read for one press)."""
    onboarding._forget()
    yield
    onboarding._forget()


@pytest.fixture(autouse=True)
def no_channel_posts():
    """Posts go through Microsoft; tests that check them use the `posts` fixture."""
    with patch("apps.teams_bot.bot_api.post_to_channel"):
        yield


@pytest.fixture(autouse=True)
def no_personal_chats():
    """1:1 messages go through Microsoft; tests that check them patch this themselves."""
    from apps.teams_bot import bot_api

    real = bot_api.send_personal
    with patch("apps.teams_bot.bot_api.send_personal") as chat:
        chat.real = real
        yield chat


@pytest.fixture(autouse=True)
def no_teams_member_lookup():
    """Screen 2 asks Teams for the presser's email when they never signed in; not in tests."""
    with patch("apps.teams_bot.bot_api.member", return_value={}) as member:
        yield member


@pytest.fixture(autouse=True)
def trusted(settings):
    settings.MICROSOFT_CLIENT_ID = "test-client"
    with patch("apps.teams_bot.views.verify_request", return_value={}):
        yield


def all_actions(items):
    """Every button in these card elements: action sets and rows that are buttons."""
    for item in items:
        if item.get("type") == "ActionSet":
            yield from item["actions"]
        if item.get("selectAction"):
            yield item["selectAction"]
        for column in item.get("columns", []):
            yield from all_actions(column.get("items", []))
        yield from all_actions(item.get("items", []))


def press(card, title, as_user=("aad-1", "Priya Sharma"), **inputs):
    """
    Press a button on `card` (sending `inputs`) and return the card Teams shows next.
    `as_user` is who presses it: (Entra id, name).
    """
    found = [*card["actions"], *all_actions(card["body"])]
    action = next(a for a in found if a.get("title") == title)
    data = {**action["data"]}
    if action.get("associatedInputs") != "none":
        data.update(inputs)
    assert action["type"] == "Action.Submit"
    # Teams sends an Action.Submit press as a message: the button data plus the inputs.
    activity = {
        "type": "message",
        "id": "1700000000002",
        "replyToId": "1700000000001",
        "serviceUrl": SERVICE,
        "from": {"id": "29:x", "name": as_user[1], "aadObjectId": as_user[0]},
        "conversation": {"id": "19:dash@thread.tacv2;messageid=1700000000001"},
        "channelData": {"tenant": {"id": TENANT}},
        "value": data,
    }
    with (
        patch("apps.teams_bot.views._run_later", lambda fn, *args: fn(*args)),
        patch("apps.teams_bot.bot_api.update") as update,
    ):
        res = Client().post(URL, json.dumps(activity), content_type="application/json")
    assert res.status_code == 200
    # The card that was pressed is replaced in place with the next one.
    service_url, sent, message_id, message = update.call_args.args
    assert (service_url, sent["id"], message_id) == (SERVICE, activity["id"], "1700000000001")
    attachment = message["attachments"][0]
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    return attachment["content"]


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


def buttons(card):
    """The card's button titles, without the ← Back that every card after screen 1 has."""
    titles = [a["title"] for a in card["actions"]]
    return titles[1:] if titles[:1] == ["← Back"] else titles


def screen_two(db):
    return press(onboarding.first_card(), "Looks good, continue →")


def screen_three():
    two = press(onboarding.first_card(), "Looks good, continue →")
    return press(
        two,
        "Continue to Microsoft Teams →",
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
    assert title(card) == "What iso42001ready will be able to do"
    assert "Create the ISO42001 Dashboard channel" in texts(card)
    assert "GAIC Alerts" not in texts(card)
    assert buttons(card) == ["Looks good, continue →"]


def test_screen_one_follows_the_welcome_card_design(client):
    card = onboarding.first_card()
    hero = card["body"][0]
    assert hero["backgroundImage"]["url"].split("?v=")[0].endswith("/api/v1/teams/art/hero.png")
    assert "Privacy first · ISO/IEC 42001 aligned" in texts(card)
    pictures = re.findall(r"/api/v1/teams/art/([\w-]+)\.png", texts(card))
    assert pictures == [
        "hero",
        "logo",
        "step-1",
        "icon-channel",
        "tag-yes",
        "icon-post",
        "tag-yes",
        "icon-people",
        "tag-yes",
        "icon-private",
        "tag-never",
        "icon-admin",
    ]
    for name in pictures:
        res = client.get(f"/api/v1/teams/art/{name}.png")
        assert res.status_code == 200 and res["Content-Type"] == "image/png"
    assert client.get("/api/v1/teams/art/missing.png").status_code == 404


def test_screens_two_to_five_follow_the_designs(db, client):
    def pictures(card):
        return re.findall(r"/api/v1/teams/art/([\w-]+)\.png", texts(card))

    two = screen_two(db)
    assert pictures(two) == ["hero", "logo", "step-2", "icon-admin"]
    three = screen_three()
    assert pictures(three) == ["hero", "logo", "step-3", "num-1", "num-2"]
    four = screen_four()
    assert pictures(four)[:4] == ["hero", "logo", "step-4", "join"]
    assert "IT WILL BE ABLE TO" in texts(four) and "Team name and description" in texts(four)
    assert pictures(four).count("tag-yes") == 4 and pictures(four).count("tag-never") == 1
    five = press(four, "Accept ✓")
    assert pictures(five) == [
        "hero-installed",
        "logo",
        "step-5",
        "party",
        "pill-installed",
        "flow-1",
        "flow-2",
        "badge-pro",
    ]
    assert "HOW IT WORKS" in texts(five) and "**Pro trial: everything" in texts(five)
    for name in {*pictures(two), *pictures(three), *pictures(four), *pictures(five)}:
        assert client.get(f"/api/v1/teams/art/{name}.png").status_code == 200


def test_full_flow_one_to_five_and_saves_answers(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")

    two = screen_two(db)
    assert title(two) == "Where do you build, sell or use AI?"
    assert re.findall(r'"id": "(\w+)"', texts(two)) == ["regions", "email", "agree"]

    three = screen_three()
    assert title(three) == "Try iso42001ready as your team would"
    # No chat-app or regions questions on screen 3: only plan and organisation.
    assert re.findall(r'"id": "(\w+)"', texts(three)) == ["plan", "org", "agree"]
    assert "Where does your team chat?" not in texts(three)
    assert "Where do you build" not in texts(three)

    four = screen_four()
    assert title(four) == "iso42001ready is asking to join Northwind Group"
    # Nothing of the sign-up is saved yet (only where Teams is, for the daily job).
    assert set(TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding) == {"service_url"}

    five = press(four, "Accept ✓")
    assert title(five) == "iso42001ready is installed"
    assert "Hi **Priya Sharma**!" in texts(five)
    assert "CN China, IN India" in texts(five)
    assert "Pro trial" in texts(five)
    assert buttons(five) == ["⏩ Use defaults", "🚀 Start"]

    saved = stored()
    signup = saved["signup"]
    assert signup["regions"] == ["cn", "in"] and signup["plan"] == "pro"
    assert signup["org"] == "Northwind Group" and signup["platform"] == "teams"
    assert signup["email"] == "priya@contoso.com"
    assert saved["accepted"]["name"] == "Priya Sharma" and saved["accepted"]["at"]


def test_screen_two_needs_a_region_and_the_terms(db):
    two = screen_two(db)
    again = press(two, "Continue to Microsoft Teams →", regions="", plan="free", agree="true")
    assert title(again) == "Where do you build, sell or use AI?"
    assert "Pick at least one region." in texts(again)

    again = press(two, "Continue to Microsoft Teams →", regions="eu", plan="free", agree="false")
    assert "Please accept the terms to continue." in texts(again)

    picker = next(b for b in two["body"] if b.get("id") == "regions")
    assert picker["isRequired"] is True and picker["errorMessage"] == "Pick at least one region."


def test_screen_two_without_regions_stays_on_screen_two(db):
    # Teams leaves an empty multi-select out of the data it sends.
    again = press(screen_two(db), "Continue to Microsoft Teams →", plan="free", agree="true")
    assert title(again) == "Where do you build, sell or use AI?"
    assert "Pick at least one region." in texts(again)


def test_screen_three_without_regions_goes_back_to_the_region_picker(db):
    three = screen_three()
    action = next(a for a in three["actions"] if a["title"] == "Add to Microsoft Teams →")
    state = json.loads(action["data"]["s"])
    del state["regions"]
    action["data"]["s"] = json.dumps(state)
    again = press(three, "Add to Microsoft Teams →", org="Northwind Group", agree="true")
    assert title(again) == "Where do you build, sell or use AI?"
    assert "Pick at least one region." in texts(again)


def test_screen_three_needs_organisation_name(db):
    again = press(
        screen_three(),
        "Add to Microsoft Teams →",
        plan="free",
        org="  ",
        agree="true",
    )
    assert title(again) == "Try iso42001ready as your team would"
    assert "Enter your organisation name." in texts(again)


def test_back_goes_to_the_previous_screen(db):
    assert title(press(screen_two(db), "← Back")) == "What iso42001ready will be able to do"
    four = screen_four()
    assert four["actions"][0]["title"] == "← Back"
    back = press(four, "← Back")
    assert title(back) == "Try iso42001ready as your team would"
    org = next(b for b in back["body"] if b.get("id") == "org")
    assert org["value"] == "Northwind Group"


def find_input(card, input_id):
    """An input anywhere on the card (forms put some side by side in columns)."""

    def walk(items):
        for item in items:
            if item.get("id") == input_id:
                yield item
            for column in item.get("columns", []):
                yield from walk(column.get("items", []))
            yield from walk(item.get("items", []))

    return next(walk(card["body"]))


def value_of(card, input_id):
    return find_input(card, input_id)["value"]


def test_start_opens_setup_one_prefilled_from_sign_up(db):
    six = press(press(screen_four(), "Accept ✓"), "🚀 Start")
    assert "Setup 1 of 2" in texts(six)
    assert value_of(six, "org") == "Northwind Group"
    # Dropdowns start empty: "Select ..." until the user picks.
    for input_id, placeholder in (
        ("sector", "Select sector"),
        ("size", "Select size"),
        ("hq", "Select headquarters"),
    ):
        picker = find_input(six, input_id)
        assert picker["value"] == "" and picker["placeholder"] == placeholder
        assert picker["isRequired"] is True
    assert "regions" not in re.findall(r'"id": "(\w+)"', texts(six))
    assert buttons(six) == ["Next ➡️"]


def setup_two():
    six = press(press(screen_four(), "Accept ✓"), "🚀 Start")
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
    assert "Setup 2 of 2" in texts(seven)
    laws = next(b for b in seven["body"] if b.get("id") == "laws")
    assert [c["title"] for c in laws["choices"]] == [
        "EU · EU AI Act",
        "CN · China AI rules",
    ]
    assert value_of(seven, "standards") == "iso42001"
    assert value_of(seven, "owner") == "Head of Legal & Compliance"
    assert value_of(seven, "approver") == "" and value_of(seven, "iso_months") == ""
    assert find_input(seven, "approver")["placeholder"] == "Select who approves"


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
    assert title(eight) == "Your AI governance policy is ready"
    assert "Written for **Northwind Group** in China, European Union" in texts(eight)
    assert "13 sections and 3 annexes · Draft for approval" in texts(eight)
    assert buttons(eight) == []  # only ← Back; the rest are in the card
    assert body_buttons(eight) == [
        "📄 Open the policy",
        "📝 Download Word",
        None,  # "See what is inside" shows the 16 parts
        "✏️ Edit a section",
        "⚙️ Change policy details",
        "🚀 Start 14-day Pro trial",
        "⭐ Compare plans",
    ]
    assert "#annex-c)" in texts(eight) and "ISO 42001 A.4.2 · A.6.2" in texts(eight)

    setup = stored()["setup"]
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
    eight = press(press(screen_four(), "Accept ✓"), "⏩ Use defaults")
    assert title(eight) == "Your AI governance policy is ready"

    saved = stored()
    assert saved["policy_created"]["used_defaults"] is True
    assert saved["setup"]["owner"] == "Head of Legal & Compliance"
    assert saved["setup"]["laws"] == ["cn", "in"]
    assert saved["signup"]["org"] == "Northwind Group"  # earlier answers are kept


# --- screens 9 to 14: Pro trial and team setup ------------------------------------------


class Members:
    """Graph's team member list for the organisation's team."""

    def __init__(self, status=200):
        self.status_code = status
        self.calls = 0

    def json(self):
        return {
            "value": [
                {"userId": "aad-1", "displayName": "Priya Sharma", "email": "priya@contoso.com"},
                {"userId": "aad-2", "displayName": "Sam Lee", "email": "sam@contoso.com"},
                {"userId": "aad-3", "displayName": "Alex Chen", "email": "alex@contoso.com"},
            ]
        }


@pytest.fixture
def team(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    with patch("apps.teams_bot.onboarding.bot_api.graph", return_value=Members()) as graph:
        yield graph


def policy_written():
    return press(press(screen_four(), "Accept ✓"), "⏩ Use defaults")


def trial_started():
    return press(policy_written(), "🚀 Start 14-day Pro trial")


def test_compare_plans_shows_what_pro_adds(team):
    nine = press(policy_written(), "⭐ Compare plans")
    assert title(nine) == "Compliance tracking is part of iso42001ready Pro"
    assert texts(nine).count("✓ Included") == 7  # Free: the policy; Pro: all six
    assert "ISO/IEC 42001 certification readiness" in texts(nine)
    assert buttons(nine) == ["📜 My AI policy", "🚀 Start 14-day Pro trial"]
    back = press(nine, "📜 My AI policy")
    assert title(back) == "Your AI governance policy is ready"


def test_start_trial_shows_trial_started_and_saves_end_date(team):
    ten = trial_started()
    trial = stored()["pro_trial"]
    assert trial["name"] == "Priya Sharma" and trial["started_at"]
    assert f"until **{onboarding._long_date(trial['ends_on'])}**" in texts(ten)
    assert buttons(ten) == [
        "⚙️ Set up your team and channels",
        "➕ Register AI system",
        "🏅 ISO 42001 readiness",
    ]
    # Starting again (e.g. from Compare plans) keeps the first trial and its end date.
    again = press(press(policy_written(), "⭐ Compare plans"), "🚀 Start 14-day Pro trial")
    assert stored()["pro_trial"] == trial
    assert f"until **{onboarding._long_date(trial['ends_on'])}**" in texts(again)


def test_trial_card_opens_iso_readiness(team):
    after = press(trial_started(), "🏅 ISO 42001 readiness")
    assert title(after) == "Are you ready for certification?"


def test_people_lists_the_team_members(team):
    eleven = press(trial_started(), "⚙️ Set up your team and channels")
    assert "Team setup 1 of 3" in texts(eleven)
    assert title(eleven) == "Who should be involved?"
    compliance = next(b for b in eleven["body"] if b.get("id") == "compliance")
    assert [c["title"] for c in compliance["choices"]] == [
        "Alex Chen · alex@contoso.com",
        "Priya Sharma (you) · priya@contoso.com",
        "Sam Lee · sam@contoso.com",
    ]
    assert compliance["placeholder"] == "Select a person"
    role = find_input(eleven, "default_role")
    assert role["value"] == "" and role["placeholder"] == "Select a role" and role["isRequired"]
    assert "members" not in json.dumps(eleven["actions"])  # looked up again, not carried


def full_setup():
    eleven = press(trial_started(), "⚙️ Set up your team and channels")
    twelve = press(
        eleven,
        "Next ➡️",
        compliance="aad-2,not-a-member",
        owners="aad-3",
        viewers="",
        default_role="viewer",
    )
    return press(
        twelve, "Review ✅", remind="30,7", digest="friday", privacy="public", welcome="false"
    )


def test_alerts_start_empty_and_are_required(team):
    eleven = press(trial_started(), "⚙️ Set up your team and channels")
    twelve = press(
        eleven, "Next ➡️", compliance="", owners="", viewers="", default_role="contributor"
    )
    assert "Team setup 2 of 3" in texts(twelve)
    for input_id, placeholder in (
        ("remind", "Select when to remind"),
        ("digest", "Select a day"),
        ("privacy", "Select who can see it"),
    ):
        picker = find_input(twelve, input_id)
        assert picker["value"] == "" and picker["placeholder"] == placeholder
    assert [c["title"] for c in find_input(twelve, "remind")["choices"]][0] == (
        "30, 7 and 1 day before"
    )
    assert value_of(twelve, "welcome") == "true"
    again = press(twelve, "Review ✅", digest="monday", privacy="private")
    assert "Select when to remind you." in texts(again)


def test_summary_shows_everything_chosen(team):
    thirteen = full_setup()
    assert title(thirteen) == "Check your setup"
    body = texts(thirteen)
    assert "Northwind Group" in body and "Headquarters in China" in body
    assert "Compliance team: Sam Lee" in body  # unknown ids dropped
    assert "AI system owners: Alex Chen" in body and "Viewers: _Nobody yet_" in body
    assert "Everyone else: Viewer" in body
    assert "Reminders 30 and 7 days before" in body and "Weekly digest on Friday" in body
    assert "ISO42001 Dashboard is public" in body and "Welcome messages off" in body
    assert "China AI rules" in body and "ISO/IEC 42001" in body
    assert "and invites the people above." in body


def test_edit_from_summary_returns_to_summary(team):
    people = press(full_setup(), "✏️ Edit people and roles")
    assert buttons(people)[0] == "Save ✅"
    back = press(
        people, "Save ✅", compliance="aad-1", owners="", viewers="", default_role="viewer"
    )
    assert title(back) == "Check your setup"
    assert "Compliance team: Priya Sharma" in texts(back)

    organisation = press(back, "✏️ Edit organisation")
    again = press(
        organisation, "Save ✅", org="", sector="technology", size="lt50", hq="cn", regions="cn"
    )
    assert "Enter your organisation name." in texts(again)  # still validated


def test_finish_saves_team_setup_and_shows_control_panel(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    assert title(fourteen) == "Your AI compliance hub is open"
    body = texts(fourteen)
    assert "Setup complete" in body and "0 of 7 done" in body
    assert '"title": "Label AI-generated content"' in body  # a checkbox in the checklist
    assert "You are an admin" in body
    people_tile = '"text": "3"'  # Priya (admin), Sam, Alex
    assert people_tile in body and '"text": "Laws tracked"' in body

    saved = stored()["team_setup"]
    assert saved["compliance"] == [{"aad": "aad-2", "name": "Sam Lee"}]
    assert saved["owners"] == [{"aad": "aad-3", "name": "Alex Chen"}]
    assert saved["viewers"] == [] and saved["default_role"] == "viewer"
    assert saved["reminders"] == ["30", "7"] and saved["digest"] == "friday"
    assert saved["privacy"] == "public" and saved["welcome"] is False
    assert saved["admins"][0]["name"] == "Priya Sharma" and saved["finished_at"]


def test_control_panel_buttons(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    assert buttons(fourteen) == []  # only ← Back; the rest are in the card
    settings_card = press(fourteen, "⚙️ Settings")
    assert title(settings_card) == "⚙️ Settings"
    assert "Compliance by region" in texts(press(fourteen, "🌍 Region reports"))
    assert title(press(fourteen, "📊 Compliance report")) == "Compliance report"
    assert title(press(fourteen, "🏅 ISO 42001 readiness")) == "Are you ready for certification?"
    assert title(press(fourteen, "📜 AI policy")) == "Your AI governance policy is ready"
    # People and roles opens team setup 1 of 3; Save comes back to the hub.
    people = press(fourteen, "👥 People and roles")
    assert title(people) == "Who should be involved?"
    assert buttons(people)[0] == "Save ✅"
    back = press(
        people,
        "Save ✅",
        compliance="aad-2",
        owners="",
        viewers="aad-3",
        default_role="contributor",
    )
    assert title(back) == "Your AI compliance hub is open"
    saved = stored()["team_setup"]
    assert saved["viewers"] == [{"aad": "aad-3", "name": "Alex Chen"}]
    assert saved["owners"] == [] and saved["default_role"] == "contributor"


def test_checklist_ticks_are_saved_from_the_hub(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    saved = press(fourteen, "💾 Save checklist", **{"chk_GOV-02": "true", "chk_TRN-02": "true"})
    assert "✅ Checklist saved · 2 of 7 done" in texts(saved)
    assert "2 of 7 done" in texts(saved)
    ticks = stored()["checklist"]
    assert ticks["GOV-02"]["done"] is True and ticks["GOV-02"]["by"]["name"] == "Priya Sharma"
    assert TeamsSignup.objects.get(tenant_id=TENANT).checklist_done == 2

    unticked = press(saved, "💾 Save checklist", **{"chk_GOV-02": "false"})
    assert "1 of 7 done" in texts(unticked)
    # The full checklist (screen 27) counts the ticks too.
    assert title(press(unticked, "✅ Starter checklist")) == "✅ Starter checklist · 1 of 7 done"


def test_people_fall_back_to_just_you_when_graph_fails(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    with patch("apps.teams_bot.onboarding.bot_api.graph", return_value=Members(status=403)):
        eleven = press(trial_started(), "⚙️ Set up your team and channels")
    compliance = next(b for b in eleven["body"] if b.get("id") == "compliance")
    assert [c["title"] for c in compliance["choices"]] == ["Priya Sharma (you)"]


def test_unknown_regions_are_ignored(db):
    three = press(
        screen_two(db),
        "Continue to Microsoft Teams →",
        regions="cn,xx,<script>",
        plan="free",
        agree="true",
    )
    # Screen 3 has no regions input; going back shows what screen 2 kept.
    two_again = press(three, "← Back")
    regions = next(b for b in two_again["body"] if b.get("id") == "regions")
    assert regions["value"] == "cn"


@pytest.mark.parametrize("text", ["setup", "<at>iso42001ready</at> setup", "Start"])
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
    assert title(card) == "What iso42001ready will be able to do"


# --- welcome posts when setup finishes (screens 15 to 17) ------------------------------


@pytest.fixture(autouse=True)
def run_follow_ups_inline():
    """Background follow-ups (Teams posts) run straight away in tests."""
    with patch("apps.teams_bot.onboarding._in_background", lambda fn, *args: fn(*args)):
        yield


@pytest.fixture
def posts():
    with patch("apps.teams_bot.onboarding.bot_api.post_to_channel") as post:
        yield post


def with_dashboard():
    TeamsWorkspace.objects.filter(tenant_id=TENANT).update(dashboard_channel_id="19:dash@thread")


def test_finishing_setup_posts_the_welcome_card_once(team, posts):
    with_dashboard()
    thirteen = full_setup()
    press(thirteen, "🚀 Finish setup")

    cards = [call.args[3]["attachments"][0]["content"] for call in posts.call_args_list]
    assert [call.args[2] for call in posts.call_args_list] == ["19:dash@thread"]
    assert title(cards[0]) == "Welcome to your AI compliance hub"
    assert "Channel ready" in texts(cards[0]) and "Share the report" in texts(cards[0])
    assert body_buttons(cards[0]) == [
        "➕ Register AI system",
        "📊 Compliance report",
    ]
    assert buttons(cards[0]) == ["📚 Regulation library"]
    assert stored()["welcome_posted_at"]
    signup = TeamsSignup.objects.get(tenant_id=TENANT)
    assert signup.step == 15 and signup.welcome_posted_at and signup.completed

    press(thirteen, "🚀 Finish setup")  # finishing again, e.g. after an edit
    assert posts.call_count == 1


def test_welcome_card_buttons_open_the_compliance_report(team, posts):
    card = onboarding.governance_welcome_card({"org": "Northwind Group"})
    after = press(card, "📊 Compliance report")
    assert "Compliance report" in texts(after) and "Northwind Group" in texts(after)

    after = press(onboarding.reports_welcome_card({}), "📊 Compliance report")
    assert title(after) == "Compliance report"


def test_no_dashboard_channel_means_no_posts_but_setup_still_finishes(team, posts):
    fourteen = press(full_setup(), "🚀 Finish setup")
    assert title(fourteen) == "Your AI compliance hub is open"
    posts.assert_not_called()


# --- regulation library (screens 18, 28, 29, 30) ---------------------------------------


def library_state(regions=("cn",)):
    return {"org": "Northwind Group", "regions": list(regions)}


def test_control_panel_opens_region_briefing(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    eighteen = press(fourteen, "🗺️ Region briefing")
    assert title(eighteen) == "What applies where you operate"
    body = texts(eighteen)
    assert "1 law tracked in China, and what to do first." in body
    assert "Region briefing" in body and "**CN China**" in body
    assert "**China AI rules**" in body and "✅ In force" in body
    assert "No dated milestone ahead" in body
    assert "☐ Check algorithm filing requirements" in body
    assert body_buttons(eighteen) == [None, "➕ Register AI system", "✅ Starter checklist"]
    assert buttons(eighteen) == ["📚 Regulation library", "⏰ Deadlines"]


def test_region_briefing_says_which_regions_are_not_in_the_library_yet():
    card = onboarding.region_briefing_card(library_state(["cn", "in", "eu"]))
    assert "2 laws tracked in China and European Union" in texts(card)
    assert "Laws for India are being added" in texts(card)


def test_start_checklist_opens_the_starter_checklist(db):
    after = press(onboarding.region_briefing_card(library_state()), "✅ Starter checklist")
    assert title(after) == "✅ Starter checklist · 0 of 7 done"


def test_library_lists_laws_and_opens_the_detail(db):
    welcome = onboarding.governance_welcome_card(library_state())
    library = press(welcome, "📚 Regulation library")
    assert title(library) == "Regulation library"
    assert "15 laws and frameworks, 1 tracked for you." in texts(library)
    assert buttons(library) == ["⏰ Deadlines"]

    detail = press(library, "🇨🇳 China AI rules")
    assert title(detail) == "Regulation library"  # the law opens in its row
    body = texts(detail)
    assert "Cyberspace Administration of China (CAC)" in body
    assert "PIPL fines up to RMB 50m" in body
    assert "● Passed · 15 August 2023 · Interim Measures for Generative AI Services" in body
    assert "6 REQUIREMENTS" in body
    assert "Transparent and fair automated decisions" in body
    assert "PIPL Art. 24, 55 · ISO 42001 A.7.3, A.7.5, 6.1.4" in body
    assert "Regulator" not in texts(library)  # closed until a law is pressed


def test_library_shows_every_law_whatever_the_regions():
    card = onboarding.regulation_library_card(library_state(["in"]))
    assert "15 laws and frameworks, 0 tracked for you." in texts(card)
    assert "TRACKED FOR YOU" not in texts(card) and "ALSO IN THE LIBRARY" in texts(card)


def test_unknown_law_code_is_ignored(db):
    library = onboarding.regulation_library_card(library_state())
    action = next(a for a in all_actions(library["body"]) if a["title"] == "🇦🇪 UAE AI framework")
    action["data"]["law"] = "not-a-law"
    after = press(library, "🇦🇪 UAE AI framework")
    assert title(after) == "Regulation library" and "Regulator" not in texts(after)


def test_no_deadlines_in_the_next_year(db):
    card = press(onboarding.alerts_welcome_card(library_state(["in"])), "⏰ Upcoming deadlines")
    assert title(card) == "Key legal dates"
    assert "Nothing in the next 12 months for your regions." in texts(card)
    assert "No dates in the next 12 months" in texts(card)
    assert "📅 Add to my calendar" not in body_buttons(card)


def test_upcoming_deadlines_are_listed_in_date_order(db):
    from datetime import date

    TeamsWorkspace.objects.create(
        tenant_id=TENANT, status="ready", onboarding={"setup": library_state()}
    )
    with patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 6, 1)):
        card = onboarding.deadlines_card({**library_state(), "tenant": TENANT})
        body = texts(card)
        assert "dates in the next 12 months for your regions." in body
        assert body.index('"Sep 2025"') < body.index('"Jan 2026"')
        assert "in 92 days" in body
        assert "Already passed" in body and "15 August 2023" in body  # in its fold
        assert "Reminders are posted on the days you choose in Alerts." in body
        assert body_buttons(card)[-2:] == ["📅 Add to my calendar", "📋 See what to do"]
        reminder = press(card, "⏰ China AI rules")
    assert title(reminder) == "China AI rules: 92 days to go"
    assert "1 September 2025" in texts(reminder)
    assert "NO AI SYSTEM REGISTERED UNDER THIS LAW YET" in texts(reminder)
    assert buttons(reminder) == ["📚 About this law"]


# --- AI systems (screens 19, 20, 24) ----------------------------------------------------


def system_state():
    return {"org": "Northwind Group", "regions": ["cn", "in"], "size": "1000+"}


def register(card=None, **inputs):
    card = card or onboarding.governance_welcome_card(system_state())
    return press(card, "➕ Register AI system", **inputs)


def assess(nineteen, **inputs):
    answers = {
        "sys_name": "CV Screening Assistant",
        "sys_purpose": "Ranks job applicants for recruiters",
        "sys_owner": "aad-2",
        "sys_role": "deployer",
        "sys_regions": "cn",
        "sys_decisions": "employment",
        "sys_traits": "personal_data,chats",
        "sys_size": "medium",
        "sys_public": "false",
        **inputs,
    }
    return press(nineteen, "Assess 🚀", **answers)


def test_register_form_is_prefilled_from_setup(team):
    nineteen = register()
    assert title(nineteen) == "Register an AI system" and "Step 1 of 4" in texts(nineteen)
    inputs = {b["id"]: b for b in nineteen["body"] if "id" in b}
    assert list(inputs) == [
        "sys_name",
        "sys_purpose",
        "sys_owner",
        "sys_role",
        "sys_regions",
        "sys_decisions",
        "sys_traits",
        "sys_banned",
        "sys_size",
        "sys_public",
    ]
    assert inputs["sys_name"]["value"] == "" and inputs["sys_name"]["isRequired"]
    assert inputs["sys_owner"]["value"] == "aad-1"  # whoever registers it
    assert [c["title"] for c in inputs["sys_owner"]["choices"]] == [
        "Alex Chen · alex@contoso.com",
        "Priya Sharma (you) · priya@contoso.com",
        "Sam Lee · sam@contoso.com",
    ]
    assert inputs["sys_regions"]["value"] == "cn,in"
    assert len(inputs["sys_regions"]["choices"]) == 18
    assert len(inputs["sys_decisions"]["choices"]) == 12
    # The banned uses are asked on their own.
    assert len(inputs["sys_traits"]["choices"]) == 13
    assert [c["title"] for c in inputs["sys_banned"]["choices"]][0] == "Social scoring of people"
    assert inputs["sys_size"]["value"] == "large"
    assert inputs["sys_role"]["value"] == ""
    assert inputs["sys_role"]["placeholder"] == "Select a role"
    assert buttons(nineteen) == ["Assess 🚀"]


def test_register_buttons_on_trial_and_control_panel_open_the_form(team):
    assert title(press(trial_started(), "➕ Register AI system")) == "Register an AI system"
    fourteen = press(full_setup(), "🚀 Finish setup")
    assert title(press(fourteen, "➕ Register AI system")) == "Register an AI system"


def test_register_needs_a_name_and_a_region(team):
    again = assess(register(), sys_name=" ")
    assert title(again) == "Register an AI system" and "Enter the system name." in texts(again)
    again = assess(register(), sys_role="")
    assert "Select your role for this system." in texts(again)
    again = assess(register(), sys_regions="")
    assert "Pick at least one region." in texts(again)
    assert stored()["systems"] == []


def test_assess_saves_the_system_and_shows_the_assessment(team):
    twenty = assess(register())
    body = texts(twenty)
    assert title(twenty) == "CV Screening Assistant"
    assert "Matched to 2 laws and frameworks · Owner: Sam Lee" in body
    assert "Risk tier: Limited risk" in body and "🔴 At risk" in body
    assert "0%" in body and "requirements still need evidence." in body
    # Only the China obligations for these traits (chats, personal data), as in the design.
    assert "User agreements" in body and "GenAI Measures Art. 9-10, 15" in body
    assert "PIPL Art. 24, 55" in body
    assert "Algorithm filing" not in body
    assert "**China AI rules**" in body and "**ISO/IEC 42001**" in body
    assert "Add evidence: Transparency notice to users" in body_buttons(twenty)
    assert "Context of the organisation" not in body  # only the first law is open
    iso = press(twenty, "⚖️ ISO/IEC 42001")
    assert title(iso) == "CV Screening Assistant"
    assert "Context of the organisation" in texts(iso) and "and 12 more · see Gaps" in texts(iso)
    assert "User agreements" not in texts(iso)
    assert body_buttons(twenty)[-2:] == ["🧾 Record evidence", "📊 Compliance report"]
    assert buttons(twenty) == ["✏️ Edit answers", "🎯 Gaps"]

    [system] = stored()["systems"]
    assert system["name"] == "CV Screening Assistant" and system["regions"] == ["cn"]
    assert system["owner"] == "aad-2" and system["owner_name"] == "Sam Lee"
    assert system["traits"] == ["personal_data", "chats"]
    assert system["decisions"] == ["employment"] and system["public"] is False
    assert system["registered_by"]["name"] == "Priya Sharma" and system["registered_at"]


def test_pressing_assess_again_updates_the_same_system(team):
    nineteen = register()
    assess(nineteen)
    assess(nineteen, sys_name="CV Screener v2")
    systems = stored()["systems"]
    assert [s["name"] for s in systems] == ["CV Screener v2"]

    assess(register())  # a new form is a new system
    assert len(stored()["systems"]) == 2


def test_assessment_flags_prohibited_practices_and_regions_without_laws(team):
    twenty = assess(register(), sys_regions="cn,in", sys_traits="social_scoring")
    body = texts(twenty)
    assert "Risk tier: ⛔ Possibly prohibited" in body
    assert "At least one law bans this use (Social scoring of people)" in body
    assert "posted in ISO42001 Dashboard for review" in body
    assert "Laws for India are being added" in body
    assert "This use is banned" in body
    [system] = stored()["systems"]
    assert system["review"]["status"] == "pending"


def test_owner_must_be_a_team_member(team):
    assess(register(), sys_owner="someone-else")
    [system] = stored()["systems"]
    assert system["owner"] == "aad-1"


def test_gaps_show_the_next_best_actions(team):
    twentyfour = press(assess(register()), "🎯 Gaps")
    assert title(twentyfour) == "Next best actions"
    body = texts(twentyfour)
    assert "What is missing for CV Screening Assistant, most useful first." in body
    assert "29 open gaps" in body  # 29 controls in all
    assert "11 organisation-wide · 18 for one system" in body
    assert "📜 **AI policy & acceptable-use standard**" in body
    assert "CV Screening Assistant · China AI rules, ISO/IEC 42001" in body
    assert "Show 21 more" in body
    assert "Show 21 more" in body_buttons(twentyfour)
    assert body_buttons(twentyfour)[-2:] == ["📋 Work through them", "📊 Compliance report"]
    form = press(twentyfour, "🧾 AI policy & acceptable-use standard")
    assert find_input(form, "ev_control")["value"] == "GOV-02"
    tasks = press(twentyfour, "📋 Work through them")
    assert title(tasks) == "What to do next"


def test_actions_without_china_only_close_iso_obligations(team):
    body = texts(press(assess(register(), sys_regions="eu"), "🎯 Gaps"))
    assert "China AI rules" not in body
    assert "CV Screening Assistant · EU AI Act, ISO/IEC 42001" in body


# --- evidence, tasks and the starter checklist (screens 21, 22, 23, 27) -----------------


def evidence():
    return stored().get("evidence", [])


def body_buttons(card):
    return [a.get("title") for a in all_actions(card["body"])]


def test_my_tasks_lists_the_next_five_with_buttons(team):
    twentythree = press(press(assess(register()), "🎯 Gaps"), "📋 Work through them")
    assert title(twentythree) == "What to do next"
    body = texts(twentythree)
    assert "29 open tasks" in body and "Here are the 5 to start with." in body
    assert "1 AI system" in body
    assert "**1** 📜 **AI policy & acceptable-use standard** · Organisation-wide" in body
    assert "**3** 📢 **Transparency notice to users** · CV Screening Assistant" in body
    assert "Counts towards 3 requirements in China AI rules, ISO/IEC 42001" in body
    assert "**5** 🏛️ **AI governance structure & accountable owner** · Organisation-wide" in body
    assert "Counts towards 2 requirements in ISO/IEC 42001" in body
    found = body_buttons(twentythree)
    assert found[:2] == ["1 · 🧾 Record evidence", "1 · ➖ Not applicable"]
    assert found[10:] == ["🎯 See all gaps", "📊 Compliance report"]
    assert buttons(twentythree) == ["➕ Register AI system", "↺ Start the tasks again"]


def test_record_evidence_saves_and_leaves_the_task_list(team):
    twentythree = press(press(assess(register()), "🎯 Gaps"), "📋 Work through them")
    twentyone = press(twentythree, "2 · 🧾 Record evidence")
    assert "For **CV Screening Assistant**" in texts(twentyone)
    inputs = {b["id"]: b for b in twentyone["body"] if "id" in b}
    assert list(inputs) == ["ev_control", "ev_status", "ev_link", "ev_note"]
    assert inputs["ev_control"]["value"] == "IMP-01"
    assert len(inputs["ev_control"]["choices"]) == 29
    assert inputs["ev_status"]["value"] == "" and inputs["ev_status"]["isRequired"]
    assert title(twentyone) == "Record evidence" and "Step 3 of 4" in texts(twentyone)

    twentytwo = press(
        twentyone,
        "Save ✅",
        ev_control="IMP-01",
        ev_status="implemented",
        ev_link="https://wiki.example.com/impact-assessment",
        ev_note="Signed off by Legal",
    )
    assert (
        "✅ ⚖️ **Algorithmic / fundamental-rights impact assessment** marked **implemented** "
        "for CV Screening Assistant."
    ) in texts(twentytwo)
    assert title(twentytwo) == "Evidence saved"
    assert buttons(twentytwo) == ["➡️ Next task", "📋 My tasks", "🔎 Open assessment"]
    assert body_buttons(twentytwo) == ["🔗 Open the proof"]
    assert "UP NEXT" in texts(twentytwo)

    [record] = evidence()
    assert record["control"] == "IMP-01" and record["status"] == "implemented"
    assert record["system_name"] == "CV Screening Assistant" and record["system"]
    assert record["link"] == "https://wiki.example.com/impact-assessment"
    assert record["by"]["name"] == "Priya Sharma" and record["at"]

    tasks = press(twentytwo, "📋 My tasks")
    assert "Algorithmic / fundamental-rights impact assessment" not in texts(tasks)
    assert "**2** 📢 **Transparency notice to users**" in texts(tasks)
    assert title(press(twentytwo, "🔎 Open assessment")) == "CV Screening Assistant"


def test_evidence_form_checks_the_link_and_needs_proof(team):
    twentyone = press(assess(register()), "🧾 Record evidence")
    again = press(twentyone, "Save ✅", ev_control="HUM-02", ev_status="implemented", ev_link="")
    assert "Add a link to the proof or a note." in texts(again)
    again = press(twentyone, "Save ✅", ev_control="HUM-02", ev_status="partial", ev_link="wiki")
    assert "The link must start with https://" in texts(again)
    saved = press(twentyone, "Save ✅", ev_control="HUM-02", ev_status="planned", ev_link="")
    assert "🙋 **Contest, appeal & opt-out rights** marked **planned**" in texts(saved)
    assert [r["status"] for r in evidence()] == ["planned"]


def add_evidence(card, control):
    """Press the assessment's Add evidence button for this control."""
    found = all_actions(card["body"])
    action = next(a for a in found if (a.get("data") or {}).get("control") == control)
    return press({"body": [], "actions": [action]}, action["title"])


def test_recording_again_replaces_and_prefills(team):
    twenty = assess(register())
    save = {"ev_control": "IMP-01", "ev_link": "https://x.example/1"}
    press(press(twenty, "🧾 Record evidence"), "Save ✅", ev_status="partial", **save)
    again = add_evidence(press(twenty, "🎯 Gaps"), "IMP-01")
    inputs = {b["id"]: b for b in again["body"] if "id" in b}
    assert inputs["ev_status"]["value"] == "partial"
    assert inputs["ev_link"]["value"] == "https://x.example/1"
    press(again, "Save ✅", ev_status="implemented", **save)
    assert [r["status"] for r in evidence()] == ["implemented"]


def test_not_applicable_closes_the_task(team):
    twentythree = press(press(assess(register()), "🎯 Gaps"), "📋 Work through them")
    after = press(twentythree, "2 · ➖ Not applicable")
    assert title(after) == "What to do next"  # stays on My tasks
    assert "Algorithmic / fundamental-rights impact assessment marked not applicable." in texts(
        after
    )
    assert "**Algorithmic / fundamental-rights impact assessment**" not in texts(after)
    assert [(r["control"], r["status"]) for r in evidence()] == [("IMP-01", "na")]

    undone = press(after, "↩️ Undo")
    assert title(undone) == "What to do next"
    assert "is back in your tasks." in texts(undone)
    assert "**Algorithmic / fundamental-rights impact assessment**" in texts(undone)
    assert evidence() == []
    assert "↩️ Undo" not in body_buttons(undone)


def test_undo_puts_back_what_was_recorded_before(team):
    twenty = assess(register())
    press(press(twenty, "🧾 Record evidence"), "Save ✅", ev_control="IMP-01", ev_status="planned")
    tasks = press(press(twenty, "🎯 Gaps"), "📋 Work through them")
    number = next(t for t in all_texts(tasks) if "Algorithmic" in t).split("**")[1]
    after = press(tasks, f"{number} · ➖ Not applicable")
    assert [r["status"] for r in evidence()] == ["na"]
    press(after, "↩️ Undo")
    assert [r["status"] for r in evidence()] == ["planned"]


def test_my_tasks_from_control_panel_uses_the_latest_system(team):
    assess(register())
    fourteen = press(full_setup(), "🚀 Finish setup")
    tasks = press(fourteen, "📋 My tasks")
    assert "· CV Screening Assistant" in texts(tasks)


def test_my_tasks_without_a_system_shows_organisation_tasks(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    tasks = press(fourteen, "📋 My tasks")
    assert title(tasks) == "What to do next"
    assert "Organisation-wide" in texts(tasks) and "CV Screening" not in texts(tasks)


def test_starter_checklist_records_organisation_wide_evidence(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    checklist = press(fourteen, "✅ Starter checklist")
    body = texts(checklist)
    assert title(checklist) == "✅ Starter checklist · 0 of 7 done"
    assert "For your organisation and CN China. Each item is an organisation-wide" in body
    assert "**1** ❌ Approve your AI policy" in body
    assert "📜 AI policy & acceptable-use standard · All regions" in body
    assert "**5** ❌ Check algorithm filing requirements" in body
    assert "🗳️ Regulatory registration / filing · CN" in body

    form = press(checklist, "6 · 🧾 Record evidence")
    assert "For **your organisation**" in texts(form)
    saved = press(
        form, "Save ✅", ev_control="TRN-02", ev_status="implemented", ev_note="Labels live"
    )
    assert "marked **implemented** for your organisation." in texts(saved)
    assert "stays in My tasks" not in texts(saved)
    assert buttons(saved) == ["➡️ Next task", "📋 My tasks", "✅ Starter checklist"]
    assert evidence()[0]["system"] == ""

    checklist = press(saved, "✅ Starter checklist")
    assert title(checklist) == "✅ Starter checklist · 1 of 7 done"
    # Done items lose their number; the open ones are numbered 1 to 6.
    assert '"✅ Label AI-generated content"' in texts(checklist)
    assert "**6** ❌ Run security assessments" in texts(checklist)

    for _ in range(5):
        marked = press(checklist, "1 · ➖ Not applicable")
        assert buttons(marked) == ["➡️ Next task", "📋 My tasks", "✅ Starter checklist"]
        checklist = press(marked, "✅ Starter checklist")
    assert title(checklist) == "✅ Starter checklist · 6 of 7 done"
    # The last item left has plain buttons.
    assert '"❌ Run security assessments for public generative AI"' in texts(checklist)
    assert body_buttons(checklist) == ["🧾 Record evidence", "➖ Not applicable"]

    panel = press(full_setup(), "🚀 Finish setup")
    assert "6 of 7 done" in texts(panel)
    assert '"title": "Label AI-generated content", "value": "true"' in texts(panel)


def test_every_organisation_has_a_starter_checklist(db):
    card = onboarding.starter_checklist_card(library_state(["global"]))
    assert title(card) == "✅ Starter checklist · 0 of 4 done"
    assert "For your organisation. Each item" in texts(card)
    assert "**1** ❌ Approve your AI policy" in texts(card)
    assert "**4** ❌ Train staff on safe and lawful AI use" in texts(card)


# --- compliance report, ISO 42001 readiness, weekly digest (screens 25, 26, 31) ---------


def fact(name, value):
    return f'"title": "{name}", "value": "{value}"'


def all_texts(card):
    """Every TextBlock's text on the card, nested ones included."""
    found = []

    def walk(items):
        for item in items:
            if item.get("type") == "TextBlock":
                found.append(item["text"])
            for column in item.get("columns", []):
                walk(column.get("items", []))
            walk(item.get("items", []))

    walk(card["body"])
    return found


def score(card, name):
    """The score shown next to `name` on a report row ("**name**" … "37%")."""

    def walk(items):
        for item in items:
            columns = item.get("columns") or []
            if len(columns) == 2 and columns[0]["items"]:
                first = columns[0]["items"][0]
                if first.get("text") == f"**{name}**" and columns[1]["items"]:
                    return columns[1]["items"][0]["text"]
            for column in columns:
                found = walk(column.get("items", []))
                if found:
                    return found
            found = walk(item.get("items", []))
            if found:
                return found
        return None

    return walk(card["body"])


def with_impact_assessment():
    """A registered system (China, personal data, chats) with IMP-01 implemented."""
    twenty = assess(register())
    press(
        press(twenty, "🧾 Record evidence"),
        "Save ✅",
        ev_control="IMP-01",
        ev_status="implemented",
        ev_link="https://wiki.example.com/dpia",
    )
    return twenty


def test_compliance_report_before_any_evidence(team):
    report = press(assess(register()), "📊 Compliance report")
    body = texts(report)
    assert title(report) == "Compliance report" and "Northwind Group ·" in body
    assert '"text": "0%"' in body and "🔴 At risk" in body
    assert "Best next step: AI policy & acceptable-use standard." in body
    assert score(report, "ISO/IEC 42001") == "0%" and score(report, "China AI rules") == "0%"
    assert '"text": "29"' in body  # open gaps: 18 for the system, 11 organisation-wide
    assert "Counts towards 3 requirements" in body
    assert score(report, "CV Screening Assistant") == "0%"  # by AI system


def test_compliance_report_scores_recorded_evidence(team):
    report = press(with_impact_assessment(), "📊 Compliance report")
    body = texts(report)
    # The impact assessment closes 3 of ISO/IEC 42001's areas and no China duty here.
    assert '"text": "6%"' in body
    assert score(report, "China AI rules") == "0%" and score(report, "ISO/IEC 42001") == "7%"
    assert '"text": "28"' in body
    assert score(report, "Governance") == "0%"  # among the weakest areas
    assert score(report, "Impact assessment") is None  # 100%, so not among them
    assert body_buttons(report)[-2:] == ["📄 Open full report", "🏅 ISO 42001 readiness"]
    assert buttons(report) == []


def test_partly_in_place_counts_half_and_not_applicable_is_left_out(team):
    twenty = assess(register())
    form = press(twenty, "🧾 Record evidence")
    press(form, "Save ✅", ev_control="TRN-01", ev_status="partial", ev_note="Draft notice")
    assert score(press(twenty, "📊 Compliance report"), "China AI rules") == "25%"

    tasks = press(press(twenty, "🎯 Gaps"), "📋 Work through them")
    press(tasks, "3 · ➖ Not applicable")  # TRN-01 is still listed (partly in place)
    # 0 of 1 once TRN-01 is left out
    assert score(press(twenty, "📊 Compliance report"), "China AI rules") == "0%"


def test_iso_readiness_by_clause_and_annex(team):
    report = press(with_impact_assessment(), "📊 Compliance report")
    twentysix = press(report, "🏅 ISO 42001 readiness")
    body = texts(twentysix)
    assert title(twentysix) == "Are you ready for certification?"
    assert '"text": "7%"' in body and "Getting started" in body
    assert "● Getting started  →  ○ Building the management system" in body
    assert score(twentysix, "4 Context of the organisation") == "0%"
    assert score(twentysix, "6 Planning") == "25%" and score(twentysix, "8 Operation") == "33%"
    assert score(twentysix, "A.5 Assessing impacts of AI systems") == "50%"
    assert score(twentysix, "A.10 Third-party and customer relationships") == "0%"
    assert "📢 **Transparency notice to users**" in body
    assert "ISO Cl. 7, A.8 · Also used by 12 laws" in body
    assert "Only an accredited body can certify you." in body
    found = body_buttons(twentysix)
    assert found[-2:] == ["📄 Statement of Applicability", "📊 Compliance report"]
    form = press(twentysix, "Add evidence")
    assert find_input(form, "ev_control")["value"] == "TRN-01"


def test_weekly_digest_message_posts_the_digest(team):
    press(full_setup(), "🚀 Finish setup")
    assess(register())
    activity = {
        "type": "message",
        "id": "act-1",
        "text": "<at>iso42001ready</at> digest",
        "serviceUrl": SERVICE,
        "conversation": {"id": "19:dash@thread.tacv2"},
        "channelData": {"tenant": {"id": TENANT}},
    }
    with patch("apps.teams_bot.bot_api.reply") as reply:
        Client().post(URL, json.dumps(activity), content_type="application/json")
    card = reply.call_args.args[2]["attachments"][0]["content"]
    body = texts(card)
    assert title(card) == "Your week in AI compliance" and "Northwind Group · week of" in body
    assert "🔴 At risk" in body and "Weekly digest" in body
    assert "Due in 30 days" in body and "To review" in body
    assert "**1** 📜 **AI policy & acceptable-use standard** · Organisation-wide" in body
    assert "Closes" not in body
    assert buttons(card) == ["⚙️ Digest settings"]
    gaps = press(card, "🎯 All gaps")
    assert title(gaps) == "Next best actions"
    assert "CV Screening Assistant" in texts(gaps)  # the latest registered system


def test_weekly_digest_lists_deadlines_in_the_next_30_days(db):
    from datetime import date

    with patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 12, 15)):
        card = onboarding.weekly_digest_card(library_state())
    body = texts(card)
    assert "📅 1 January 2026 – **China AI rules**: Amended Cybersecurity Law" in body
    assert "No deadlines in the next 30 days." not in body

    card = onboarding.weekly_digest_card(library_state())
    assert "No deadlines in the next 30 days." in texts(card)


# --- ← Back, start the tasks again (updated design) ------------------------------------


def test_every_card_after_the_first_has_back_first(team):
    assert onboarding.first_card()["actions"][0]["title"] != "← Back"
    fourteen = press(full_setup(), "🚀 Finish setup")
    for card in (fourteen, press(fourteen, "📋 My tasks"), press(fourteen, "📊 Compliance report")):
        assert card["actions"][0]["title"] == "← Back"


def test_back_retraces_the_screens_visited(team):
    twenty = assess(register())
    gaps = press(twenty, "🎯 Gaps")
    tasks = press(gaps, "📋 Work through them")
    assert title(press(tasks, "← Back")) == "Next best actions"
    assert title(press(press(tasks, "← Back"), "← Back")) == "CV Screening Assistant"
    # Going back never saves again: the system is saved once.
    press(twenty, "← Back")
    assert len(stored()["systems"]) == 1


def test_welcome_posts_and_digest_go_back_to_the_control_panel(team, posts):
    with_dashboard()
    press(full_setup(), "🚀 Finish setup")
    welcome = posts.call_args_list[0].args[3]["attachments"][0]["content"]
    assert welcome["actions"][0]["title"] == "← Back"
    assert title(press(welcome, "← Back")) == "Your AI compliance hub is open"
    digest = onboarding.digest_for(TENANT)
    assert title(press(digest, "← Back")) == "Your AI compliance hub is open"


def test_no_open_tasks_and_start_again(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    tasks = press(fourteen, "📋 My tasks")
    for _ in range(11):  # the eleven organisation-wide tasks
        tasks = press(tasks, "1 · ➖ Not applicable")
    assert "No open tasks" in texts(tasks) and "🎉 No open tasks." in texts(tasks)
    assert "Every control that applies has evidence." in texts(tasks)

    again = press(tasks, "↺ Start the tasks again")
    assert title(again) == "What to do next"
    assert evidence() == []


# --- the full regulation library (updated design, screens 28 and 29) -------------------


def test_library_lists_every_law_with_a_button_each(db):
    library = press(onboarding.governance_welcome_card(library_state()), "📚 Regulation library")
    body = texts(library)
    assert "TRACKED FOR YOU" in body and "ALSO IN THE LIBRARY" in body
    assert "**CN · China AI rules**" in body
    assert "Saudi Arabia · 📝 Draft" in body
    laws = [t for t in body_buttons(library) if t != "🔎 Search"]
    assert len(laws) == 15
    assert laws[:3] == ["🇨🇳 China AI rules", "🇸🇦 SDAIA RAI Policy", "🇦🇪 UAE AI framework"]
    assert "🇺🇸 Texas TRAIGA" in laws

    found = press(library, "🔎 Search", find="colorado")
    assert [t for t in body_buttons(found) if t != "🔎 Search"] == ["🇺🇸 Colorado AI Act"]
    assert value_of(found, "find") == "colorado"
    nothing = press(library, "🔎 Search", find="zzz")
    assert "Nothing matches your search." in texts(nothing)
    everything = press(nothing, "🔎 Search", find="")  # a cleared search shows all again
    assert len([t for t in body_buttons(everything) if t != "🔎 Search"]) == 15


def test_law_detail_shows_notes_open_items_and_more_obligations(db):
    library = press(onboarding.governance_welcome_card(library_state()), "📚 Regulation library")
    eu = press(library, "🇪🇺 EU AI Act")
    body = texts(eu)
    assert "European AI Office; national market surveillance authorities" in body
    assert "2 February 2025 · Prohibitions (Art. 5) and AI literacy (Art. 4) apply" in body
    assert "Digital Omnibus" in body
    assert "23 REQUIREMENTS" in body
    assert "Ensure sufficient AI literacy of staff" in body
    assert "Art. 4 · ISO 42001 7.2, 7.3, A.4.6" in body
    assert "and 16 more" in body

    sdaia = press(library, "🇸🇦 SDAIA RAI Policy")
    assert "Open items: Effective dates and phase-in timetable" in texts(sdaia)
    assert "○ Ahead · TBC · Phase 1" in texts(sdaia)


def test_regions_cover_their_states_and_country():
    from apps.teams_bot import regulations

    us = [law["code"] for law in regulations.laws_for(["us"])]
    assert us[0] == "us-federal" and "us-co-ai-act" in us and len(us) == 7
    assert [law["code"] for law in regulations.laws_for(["us-co"])] == [
        "us-federal",
        "us-co-ai-act",
    ]
    assert regulations.laws_for(["in"]) == []


def test_every_obligation_maps_to_a_control():
    from apps.teams_bot import regulations

    for law in regulations.REGULATIONS:
        for obligation in law["obligations"]:
            assert obligation[2] in regulations.ISO_TO_CONTROL, (law["code"], obligation)


def test_eu_hiring_system_is_high_risk(team):
    twenty = assess(register(), sys_regions="eu,cn")
    body = texts(twenty)
    assert "Risk tier: High risk" in body
    assert "This is a high-risk system" in body
    assert "High risk · 0% ·" in body and "Limited risk · 0% ·" in body
    assert "Matched to 3 laws and frameworks" in body


# --- people and roles, region reports (screens 32, 33, 39, 40) --------------------------


def people_and_roles():
    """Screen 32, from Settings (the hub's People and roles opens team setup 1 of 3)."""
    settings_card = press(press(full_setup(), "🚀 Finish setup"), "⚙️ Settings")
    return press(settings_card, "👥 People and roles")


def test_people_and_roles_from_settings(team):
    people = people_and_roles()
    body = texts(people)
    assert title(people) == "👥 People and roles"
    assert "**🔑 Admin** (1)" in body and '"Priya Sharma"' in body
    assert "**🛡️ Compliance** (1)" in body and '"Sam Lee"' in body
    assert "**🧑‍💻 Contributor** (1)" in body and '"Alex Chen"' in body
    assert "**👀 Viewer** (0)" in body and "Nobody yet" in body
    assert "Everyone else who uses iso42001ready gets the **viewer** role." in body
    assert buttons(people) == [
        "➕ Add or change people",
        "🔑 Access requests",
        "👋 Welcome message",
        "⬅️ Control panel",
    ]
    assert title(press(people, "⬅️ Control panel")) == "Your AI compliance hub is open"


def test_change_a_persons_role(team, posts, no_personal_chats):
    with_dashboard()
    form = press(people_and_roles(), "➕ Add or change people")
    inputs = {b["id"]: b for b in form["body"] if "id" in b}
    assert list(inputs) == ["people", "role", "notify"]
    assert [c["title"] for c in inputs["people"]["choices"]] == [
        "Priya Sharma",
        "Sam Lee",
        "Alex Chen",
    ]
    assert inputs["role"]["value"] == "compliance" and inputs["notify"]["value"] == "true"

    posts.reset_mock()
    saved = press(form, "Save ✅", people="aad-3", role="compliance", notify="true")
    body = texts(saved)
    assert "✓ **Alex Chen** now has the **compliance** role." in body
    assert "**🛡️ Compliance** (2)" in body and "**🧑‍💻 Contributor** (0)" in body
    team_setup = stored()["team_setup"]
    assert [p["name"] for p in team_setup["compliance"]] == ["Sam Lee", "Alex Chen"]
    assert team_setup["owners"] == [] and team_setup["finished_at"]
    texts_posted = [c.args[3].get("text") for c in posts.call_args_list]
    assert "👋 Welcome to iso42001ready, Alex Chen!" in texts_posted
    # Alex also gets the welcome message for their role in a 1:1 chat (screen 47).
    card = no_personal_chats.call_args.args[4]["attachments"][0]["content"]
    assert title(card) == "Welcome to Northwind Group's AI compliance hub"
    assert "Hi Alex Chen, you are on the Compliance team" in texts(card)


def test_people_form_needs_someone_and_keeps_an_admin(team):
    form = press(people_and_roles(), "➕ Add or change people")
    again = press(form, "Save ✅", people="", role="viewer", notify="false")
    assert "Pick at least one person." in texts(again)
    again = press(form, "Save ✅", people="aad-1", role="viewer", notify="false")
    assert "Keep at least one admin." in texts(again)
    saved = press(form, "Save ✅", people="aad-2", role="admin", notify="false")
    assert "**🔑 Admin** (2)" in texts(saved)


def test_region_reports_score_each_region_and_open_its_report(team):
    assess(register())
    fourteen = press(full_setup(), "🚀 Finish setup")
    regions = press(fourteen, "🌍 Region reports")
    body = texts(regions)
    assert "Each region is scored only against its own laws." in body
    assert "**CN China**" in body and "1 AI system · At risk" in body
    assert "India" not in body  # no laws for India in the library yet
    assert buttons(regions) == ["📊 CN report"]

    report = press(regions, "📊 CN report")
    assert "Compliance report · CN China" in texts(report)
    assert "ISO/IEC 42001" not in [
        f["title"] for b in report["body"] if b.get("type") == "FactSet" for f in b["facts"]
    ]
    full = press(fourteen, "📊 Compliance report")
    assert "Compliance report · CN" not in texts(full)


# --- the AI policy and its documents (screens 34, 36, 37, 38) ---------------------------


def ai_policy():
    """Screen 34, from Settings → AI policy details → Create my policy."""
    settings_card = press(press(full_setup(), "🚀 Finish setup"), "⚙️ Settings")
    return press(press(settings_card, "📜 AI policy details"), "Create my policy 📜")


def link(card, title_text):
    found = [*card["actions"], *all_actions(card["body"])]
    action = next(a for a in found if a.get("title") == title_text)
    assert action["type"] == "Action.OpenUrl"
    return action["url"]


def open_link(url):
    from django.conf import settings

    assert url.startswith(f"{settings.BACKEND_URL}/api/v1/teams/docs/")
    return Client().get(url.removeprefix(settings.BACKEND_URL))


def test_ai_policy_lists_sections_and_documents(team):
    card = ai_policy()
    body = texts(card)
    assert title(card) == "Your AI governance policy"
    assert "13 sections and 3 annexes tailored to Northwind Group" in body
    assert "✓ Ready · draft for approval" in body
    assert "**1** Document control · ISO 42001 7.5 · A.2.4" in body
    assert "**A** Annex A: AI Use Case Register · ISO 42001 A.4.2 · A.6.2" in body
    assert buttons(card) == [
        "📄 Open the policy",
        "📝 Download Word",
        "✏️ Edit a section",
        "⚙️ Change policy details",
        "🧾 Mark the policy as approved",
    ]

    page = open_link(link(card, "📄 Open the policy"))
    assert page.status_code == 200 and page["Cache-Control"] == "private, no-store"
    html_text = page.content.decode()
    assert "AI Governance Policy" in html_text and "Northwind Group" in html_text
    assert "NG-GRP-POL-AI-001" in html_text
    assert "Annex C – Regulatory and standards references" in html_text

    word = open_link(link(card, "📝 Download Word"))
    assert word.status_code == 200 and word.content[:2] == b"PK"
    assert "ai-governance-policy.docx" in word["Content-Disposition"]


def test_mark_the_policy_as_approved(team):
    approved = press(ai_policy(), "🧾 Mark the policy as approved")
    assert "✓ Approved by Board of Directors on" in texts(approved)
    assert "🧾 Mark the policy as approved" not in buttons(approved)
    saved = stored()["policy_approved"]
    assert saved["name"] == "Priya Sharma" and saved["approver"] == "Board of Directors"


def test_edit_a_policy_section_and_restore_it(team):
    picker = press(ai_policy(), "✏️ Edit a section")
    section = next(b for b in picker["body"] if b.get("id") == "section")
    assert len(section["choices"]) == 16
    assert section["value"] == "" and section["placeholder"] == "Select a section"
    again = press(picker, "Next ➡️")
    assert "Select a section." in texts(again)

    form = press(picker, "Next ➡️", section="purpose")
    inputs = {b["id"]: b for b in form["body"] if "id" in b}
    assert inputs["sec_title"]["value"] == "2. Purpose and policy statement"
    assert inputs["b0"]["value"].startswith("Northwind Group will use artificial intelligence")
    assert "adopts AI deliberately" in inputs["b2"]["value"]  # the list, one item per line
    assert "restore" in inputs

    saved = press(
        form,
        "Save and update",
        sec_title="2. Purpose",
        b0="Northwind Group uses **AI** responsibly.",
        b2="first item\nsecond item",
        restore="false",
    )
    assert title(saved) == "Your AI governance policy"
    assert "✅ 2. Purpose is updated." in texts(saved)
    assert "**2** Purpose ✏️" in texts(saved)
    page = open_link(link(saved, "📄 Open the policy")).content.decode()
    assert "Northwind Group uses <b>AI</b> responsibly." in page
    assert "<li>second item</li>" in page

    restored = press(form, "Save and update", restore="true")
    assert "is back to the iso42001ready text." in texts(restored)
    assert "policy_edits" in stored()
    assert stored()["policy_edits"] == {}


def test_document_control_fields_are_edited_one_by_one(team):
    picker = press(ai_policy(), "✏️ Edit a section")
    form = press(picker, "Next ➡️", section="document-control")
    labels = [b["text"] for b in form["body"] if b.get("type") == "TextBlock"]
    assert "🗂️ Policy ID" in labels and "🗂️ Review cycle" in labels
    inputs = {b["id"]: b for b in form["body"] if "id" in b}
    assert inputs["b1_0"]["value"] == "NG-GRP-POL-AI-001"
    press(form, "Save and update", b1_1="Version 1.0", restore="false")
    edit = stored()["policy_edits"]
    assert edit["document-control"]["blocks"][1][2][1] == ["Version", "Version 1.0"]


def test_change_policy_details(team):
    details = press(ai_policy(), "⚙️ Change policy details")
    inputs = {b["id"]: b for b in details["body"] if "id" in b}
    assert list(inputs) == [
        "owner",
        "approver",
        "report_to",
        "chair",
        "effective",
        "iso_months",
        "entities",
        "tools",
        "other_tools",
    ]
    again = press(details, "Create my policy 📜", owner="", approver="board")
    assert "Enter the policy owner." in texts(again)

    card = press(
        details,
        "Create my policy 📜",
        owner="Chief Risk Officer",
        approver="leadership",
        tools="claude",
        entities="Northwind Shanghai, China, software",
    )
    assert title(card) == "Your AI governance policy"
    setup = stored()["setup"]
    assert setup["owner"] == "Chief Risk Officer" and setup["approver"] == "leadership"
    page = open_link(link(card, "📄 Open the policy")).content.decode()
    assert "Chief Risk Officer" in page and "Senior leadership team" in page
    assert "Claude for Work" in page and "Northwind Shanghai" in page


def test_report_and_iso_open_their_documents(team):
    twenty = assess(register())
    report = press(twenty, "📊 Compliance report")
    assert body_buttons(report)[-2:] == ["📄 Open full report", "🏅 ISO 42001 readiness"]
    page = open_link(link(report, "📄 Open full report")).content.decode()
    assert "Compliance by regulation" in page and "China AI rules" in page
    assert "Open gaps, best first" in page

    iso = press(report, "🏅 ISO 42001 readiness")
    assert "📄 Statement of Applicability" in body_buttons(iso)
    page = open_link(link(iso, "📄 Statement of Applicability")).content.decode()
    assert "Statement of Applicability" in page and "Context of the organisation" in page


def test_document_links_are_signed_and_expire(team, settings):
    from apps.teams_bot import documents

    url = documents.url_for(TENANT, "policy")
    assert open_link(url).status_code == 200
    assert open_link(url[:-5] + "xxxx/").status_code == 404
    assert open_link(documents.url_for("another-tenant", "policy")).status_code == 404
    assert open_link(documents.url_for(TENANT, "secrets")).status_code == 404
    with patch("apps.teams_bot.documents.LINK_DAYS", -1):
        assert open_link(url).status_code == 410


# --- QA feedback (files/gaic.xlsx) ------------------------------------------------------


def test_back_leads_out_of_the_tasks_evidence_loop(team):
    gaps = press(assess(register()), "🎯 Gaps")
    tasks = press(gaps, "📋 Work through them")
    for _ in range(2):  # tasks → evidence → saved → tasks, twice
        form = press(tasks, "1 · 🧾 Record evidence")
        saved = press(form, "Save ✅", ev_status="planned", ev_link="", ev_note="")
        tasks = press(saved, "📋 My tasks")
    assert title(press(tasks, "← Back")) == "Next best actions"


def test_recorded_evidence_closes_an_organisation_task_without_a_system(team):
    """The tester's case: a Global organisation, no AI system, task 2 recorded."""
    tasks = press(press(full_setup(), "🚀 Finish setup"), "📋 My tasks")
    name_of_task_2 = [t for t in all_texts(tasks) if t.startswith("**2**")][0]
    form = press(tasks, "2 · 🧾 Record evidence")
    control = next(b for b in form["body"] if b.get("id") == "ev_control")["value"]
    saved = press(
        form,
        "Save ✅",
        ev_control=control,
        ev_status="implemented",
        ev_link="https://wiki.example.com/proof",
    )
    after = press(saved, "📋 My tasks")
    task_name = name_of_task_2.split("**")[3]
    assert task_name not in texts(after)
    assert [(r["control"], r["status"], r["system"]) for r in evidence()] == [
        (control, "implemented", "")
    ]


def test_partly_done_evidence_says_the_task_stays_and_shows_in_my_tasks(team):
    tasks = press(press(full_setup(), "🚀 Finish setup"), "📋 My tasks")
    form = press(tasks, "1 · 🧾 Record evidence")
    saved = press(form, "Save ✅", ev_status="partial", ev_link="", ev_note="Drafting")
    assert "This task stays in My tasks until it is implemented" in texts(saved)
    tasks = press(saved, "📋 My tasks")
    first = [t for t in all_texts(tasks) if t.startswith("**1**")][0]
    assert first.endswith("· 🟨 Partly in place")


def test_organisation_name_is_marked_required(db):
    three = screen_three()
    org = next(b for b in three["body"] if b.get("id") == "org")
    assert org["isRequired"] is True and org["errorMessage"] == "Enter your organisation name."
    assert "Organisation name (required)" in texts(three)


def test_people_forms_explain_how_to_add_team_members(team):
    TeamsWorkspace.objects.filter(tenant_id=TENANT).update(dashboard_channel_id="19:dash@thread")
    eleven = press(trial_started(), "⚙️ Set up your team and channels")
    assert "Only members of the iso42001ready team are listed." in texts(eleven)
    assert buttons(eleven) == ["Next ➡️", "➕ Add people to the team", "🔄 Refresh list"]
    add = next(a for a in eleven["actions"] if a["title"] == "➕ Add people to the team")
    assert add["type"] == "Action.OpenUrl" and add["url"].startswith("https://teams.microsoft.com/")
    assert "Team setup 1 of 3" in texts(press(eleven, "🔄 Refresh list"))

    form = press(people_and_roles(), "➕ Add or change people")
    assert "Only members of the iso42001ready team are listed." in texts(form)
    assert buttons(form) == ["Save ✅", "➕ Add people to the team", "🔄 Refresh list"]


def test_trial_card_says_what_team_setup_involves(team):
    assert "NEXT, SET UP YOUR TEAM IN 3 SHORT STEPS" in texts(trial_started())


def test_settings_open_the_setup_screens(team):
    settings_card = press(press(full_setup(), "🚀 Finish setup"), "⚙️ Settings")
    assert buttons(settings_card) == [
        "🏢 Organisation",
        "📜 AI policy details",
        "🔔 Alerts and digest",
        "👥 People and roles",
    ]
    organisation = press(settings_card, "🏢 Organisation")
    assert "Setup 1 of 2" in texts(organisation) and buttons(organisation) == ["Save ✅"]
    assert title(press(settings_card, "👥 People and roles")) == "👥 People and roles"
    assert "Your AI policy details" in texts(press(settings_card, "📜 AI policy details"))


# --- buttons that don't grey out the card (Action.Submit) ------------------------------


def test_buttons_are_submit_actions_so_teams_does_not_grey_out_the_card(team):
    for card in (onboarding.first_card(), screen_two(team), press(full_setup(), "🚀 Finish setup")):
        types = {a["type"] for a in card["actions"]} - {"Action.OpenUrl"}
        assert types == {"Action.Submit"}
        assert all(a["data"]["verb"] == onboarding.VERB for a in card["actions"] if "data" in a)


def test_a_card_that_cannot_be_updated_is_posted_again(db):
    data = {**onboarding.first_card()["actions"][0]["data"]}
    activity = {
        "type": "message",
        "id": "m-2",
        "replyToId": "m-1",
        "serviceUrl": SERVICE,
        "from": {"id": "29:x", "name": "Priya Sharma"},
        "conversation": {"id": "a:personal"},
        "channelData": {"tenant": {"id": TENANT}},
        "value": data,
    }
    with (
        patch("apps.teams_bot.views._run_later", lambda fn, *args: fn(*args)),
        patch("apps.teams_bot.bot_api.update", side_effect=onboarding.bot_api.BotApiError("gone")),
        patch("apps.teams_bot.bot_api.reply") as reply,
    ):
        res = Client().post(URL, json.dumps(activity), content_type="application/json")
    assert res.status_code == 200
    card = reply.call_args.args[2]["attachments"][0]["content"]
    assert title(card) == "Where do you build, sell or use AI?"


def test_cards_posted_with_action_execute_still_work(db):
    """Older cards in Teams send an adaptiveCard/action invoke: the answer is the next card."""
    data = {**onboarding.first_card()["actions"][0]["data"]}
    activity = {
        "type": "invoke",
        "name": "adaptiveCard/action",
        "serviceUrl": SERVICE,
        "from": {"id": "29:x", "name": "Priya Sharma"},
        "channelData": {"tenant": {"id": TENANT}},
        "value": {"action": {"type": "Action.Execute", "verb": onboarding.VERB, "data": data}},
    }
    body = Client().post(URL, json.dumps(activity), content_type="application/json").json()
    assert body["statusCode"] == 200
    assert title(body["value"]) == "Where do you build, sell or use AI?"


# --- screens 1 to 10 (files/ms-teams-screens) --------------------------------------------


def test_screen_two_fills_in_the_signed_in_email(db, no_teams_member_lookup):
    get_user_model().objects.create(
        email="priya@northwind.example", ms_oid="aad-1", ms_tenant_id=TENANT
    )
    two = screen_two(db)
    assert value_of(two, "email") == "priya@northwind.example"
    no_teams_member_lookup.assert_not_called()


def test_screen_two_asks_teams_for_the_email_of_someone_never_signed_in(db, no_teams_member_lookup):
    no_teams_member_lookup.return_value = {"userPrincipalName": "priya@contoso.com"}
    assert value_of(screen_two(db), "email") == "priya@contoso.com"
    no_teams_member_lookup.return_value = {}
    assert value_of(screen_two(db), "email") == ""


def test_setup_one_needs_every_dropdown_and_a_name_for_other(db):
    six = press(press(screen_four(), "Accept ✓"), "🚀 Start")
    again = press(six, "Next ➡️", org="Northwind Group")
    assert "Select your sector." in texts(again)
    again = press(six, "Next ➡️", org="Northwind Group", sector="other", size="lt50", hq="cn")
    assert "Enter your sector." in texts(again)
    seven = press(
        six,
        "Next ➡️",
        org="Northwind Group",
        sector="other",
        sector_other="Legal services",
        size="lt50",
        hq="cn",
    )
    assert "Setup 2 of 2" in texts(seven)


def test_setup_two_names_the_laws_and_needs_its_dropdowns(db):
    seven = setup_two()
    titles = [c["title"] for c in find_input(seven, "laws")["choices"]]
    assert titles == ["EU · EU AI Act", "CN · China AI rules"]
    again = press(seven, "Create my policy 📜", laws="cn", standards="iso42001", owner="X")
    assert "Select who approves the policy." in texts(again)


def test_editing_from_the_ready_policy_comes_back_to_it(team):
    eight = policy_written()
    picker = press(eight, "✏️ Edit a section")
    assert title(picker) == "Which part do you want to change?"
    form = press(picker, "Next ➡️", section="scope")
    assert title(form) == "Edit a section"
    saved = press(form, "Save and update", restore="false")
    assert title(saved) == "Your AI governance policy is ready"
    assert "is updated." in texts(saved)


def test_long_date():
    assert onboarding._long_date("2027-01-04") == "4 January 2027"


# --- TeamsSignup: each screen's answers saved as it is left -----------------------------


def signup_record():
    return TeamsSignup.objects.get(tenant_id=TENANT)


def test_screens_two_to_five_are_saved_one_by_one(db, no_teams_member_lookup):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    no_teams_member_lookup.return_value = {"email": "priya@contoso.com"}
    two = screen_two(db)
    assert not TeamsSignup.objects.exists()  # screen 1 saves nothing

    # Teams sends the filled-in email back with the other inputs.
    three = press(
        two,
        "Continue to Microsoft Teams →",
        regions="cn,in",
        email=value_of(two, "email"),
        agree="true",
    )
    signup = signup_record()
    assert signup.step == 2 and signup.regions == ["cn", "in"]
    assert signup.email == "priya@contoso.com" and signup.email_source == "teams"
    assert signup.terms_accepted_at and signup.updated_by["name"] == "Priya Sharma"

    four = press(three, "Add to Microsoft Teams →", plan="pro", org="Northwind Group", agree="true")
    signup = signup_record()
    assert (signup.step, signup.plan, signup.org) == (3, "pro", "Northwind Group")
    assert signup.privacy_accepted_at

    five = press(four, "Accept ✓")
    signup = signup_record()
    assert signup.step == 4 and signup.consent_accepted_at
    assert len(signup.consented_permissions) == 4

    press(five, "🚀 Start")
    signup = signup_record()
    assert (signup.step, signup.choice) == (5, "start") and signup.installed_at
    assert TeamsSignup.objects.count() == 1


def test_a_changed_email_is_saved_as_typed_and_a_bad_one_is_refused(db, no_teams_member_lookup):
    no_teams_member_lookup.return_value = {"email": "priya@contoso.com"}
    two = screen_two(db)
    again = press(
        two, "Continue to Microsoft Teams →", regions="cn", email="not-an-email", agree="true"
    )
    assert "Enter a valid email." in texts(again)
    assert not TeamsSignup.objects.exists()
    press(two, "Continue to Microsoft Teams →", regions="cn", email="me@contoso.com", agree="true")
    assert signup_record().email_source == "typed"


def test_screens_six_to_ten_are_saved_and_the_step_never_goes_back(team):
    six = press(press(screen_four(), "Accept ✓"), "🚀 Start")
    seven = press(six, "Next ➡️", org="Northwind Group", sector="financial", size="250-999", hq="cn")
    setup = stored()["setup"]
    assert (setup["sector"], setup["size"], setup["hq"]) == ("financial", "250-999", "cn")
    assert signup_record().step == 6 and signup_record().setup_saved_at

    eight = press(
        seven,
        "Create my policy 📜",
        laws="cn",
        standards="iso42001",
        owner="CRO",
        approver="board",
        iso_months="12",
    )
    signup = signup_record()
    assert signup.step == 8 and signup.policy_created_at and signup.policy_ready_at

    press(eight, "⭐ Compare plans")
    assert signup_record().compare_viewed_at

    form = press(press(eight, "✏️ Edit a section"), "Next ➡️", section="scope")
    press(form, "Save and update", restore="false")
    assert signup_record().last_policy_edit_at

    ten = press(eight, "🚀 Start 14-day Pro trial")
    signup = signup_record()
    assert signup.step == 10 and signup.trial_started_at
    assert not signup.completed  # completed when team setup finishes (screen 13)
    first_start = signup.trial_started_at

    press(ten, "← Back")  # back to screen 8: nothing goes backwards
    press(eight, "🚀 Start 14-day Pro trial")
    signup = signup_record()
    assert signup.step == 10 and signup.trial_started_at == first_start


def test_use_defaults_is_saved_as_the_choice(team):
    press(press(screen_four(), "Accept ✓"), "⏩ Use defaults")
    signup = signup_record()
    assert (signup.step, signup.choice) == (8, "defaults")
    assert signup.installed_at and signup.policy_ready_at


def test_an_organisation_set_up_before_starts_from_its_saved_answers(db):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT,
        team_id="team-1",
        status="ready",
        onboarding={
            "signup": {"regions": ["eu"], "plan": "pro", "email": "a@b.com", "org": "Old Co"},
            "accepted": {"name": "A", "aad": "x", "at": "2026-12-01T10:00:00+00:00"},
        },
    )
    press(press(screen_four(), "Accept ✓"), "🚀 Start")
    signup = signup_record()
    assert signup.step == 5 and signup.consent_accepted_at


# --- AI systems and evidence from the new designs (screens 18 to 22) --------------------


def test_edit_answers_changes_the_same_system(team):
    twenty = assess(register())
    form = press(twenty, "✏️ Edit answers")
    assert title(form) == "Edit CV Screening Assistant"
    assert value_of(form, "sys_name") == "CV Screening Assistant"
    again = press(
        form,
        "Assess 🚀",
        sys_name="CV Screener v2",
        sys_role="deployer",
        sys_regions="cn",
        sys_traits="personal_data",
        sys_banned="",
    )
    assert title(again) == "CV Screener v2"
    systems = stored()["systems"]
    assert [s["name"] for s in systems] == ["CV Screener v2"]
    assert systems[0]["traits"] == ["personal_data"]  # a cleared choice is saved as cleared


def test_banned_uses_are_saved_on_their_own(team):
    assess(register(), sys_traits="chats", sys_banned="social_scoring,not-a-use")
    [system] = stored()["systems"]
    assert system["traits"] == ["chats"] and system["banned"] == ["social_scoring"]


def test_high_risk_review_is_posted_once(team, posts):
    TeamsWorkspace.objects.filter(tenant_id=TENANT).update(dashboard_channel_id="19:dash@thread")
    nineteen = register()
    twenty = assess(nineteen, sys_regions="eu")
    assert "This is a high-risk system, so it has been posted in" in texts(twenty)
    [system] = stored()["systems"]
    assert system["review"]["status"] == "pending" and system["review"]["tier"] == "High risk"
    card = posts.call_args.args[3]["attachments"][0]["content"]
    assert "Review needed" in texts(card) and "CV Screening Assistant" in texts(card)
    assert title(press(card, "🔎 Review it")) == "Review needed: CV Screening Assistant"

    assess(nineteen, sys_regions="eu")  # assessed again: no second review
    assert posts.call_count == 1


def test_systems_and_evidence_are_counted_on_the_signup(team):
    twenty = assess(register())
    press(
        press(twenty, "🧾 Record evidence"),
        "Save ✅",
        ev_control="IMP-01",
        ev_status="planned",
    )
    signup = TeamsSignup.objects.get(tenant_id=TENANT)
    assert signup.systems_count == 1 and signup.first_system_at
    assert signup.evidence_count == 1 and signup.first_evidence_at


def test_evidence_needs_a_control_and_a_status(team):
    form = press(assess(register()), "🧾 Record evidence")
    assert find_input(form, "ev_control")["value"] == ""
    again = press(form, "Save ✅", ev_status="planned")
    assert "Select a control." in texts(again)
    again = press(form, "Save ✅", ev_control="IMP-01")
    assert "Select a status." in texts(again)


def test_next_task_opens_the_evidence_form_for_it(team):
    twenty = assess(register())
    saved = press(
        press(twenty, "🧾 Record evidence"), "Save ✅", ev_control="IMP-01", ev_status="planned"
    )
    form = press(saved, "➡️ Next task")
    assert title(form) == "Record evidence"
    assert find_input(form, "ev_control")["value"] == "GOV-02"  # the task that closes most


# --- reports and the library: usage, card size, the whole flow --------------------------


def test_reports_and_library_use_is_recorded(team):
    twenty = assess(register())
    report = press(twenty, "📊 Compliance report")
    press(report, "🏅 ISO 42001 readiness")
    library = press(onboarding.governance_welcome_card(system_state()), "📚 Regulation library")
    press(library, "🔎 Search", find="china")
    signup = TeamsSignup.objects.get(tenant_id=TENANT)
    assert signup.report_viewed_at and signup.iso_viewed_at and signup.library_searched_at


def test_big_cards_fit_in_a_teams_message(team):
    """Teams refuses cards over about 28 KB."""
    twenty = assess(register(), sys_regions="eu,cn,us,us-co,us-ca,uk,sg,ca")
    report = press(twenty, "📊 Compliance report")
    library = press(
        press(onboarding.governance_welcome_card(system_state()), "📚 Regulation library"),
        "🇪🇺 EU AI Act",
    )
    for card in (twenty, report, library, press(report, "🏅 ISO 42001 readiness")):
        assert len(json.dumps(card, ensure_ascii=False).encode()) < 28_000, title(card)


def test_the_whole_flow_from_screen_one_to_the_library(team, posts):
    """Every screen in the design order, pressing what a new organisation would."""
    TeamsWorkspace.objects.filter(tenant_id=TENANT).update(dashboard_channel_id="19:dash@thread")
    one = onboarding.first_card()
    two = press(one, "Looks good, continue →")
    three = press(two, "Continue to Microsoft Teams →", regions="cn", agree="true")
    four = press(three, "Add to Microsoft Teams →", plan="pro", org="Northwind Group", agree="true")
    five = press(four, "Accept ✓")
    six = press(five, "🚀 Start")
    seven = press(six, "Next ➡️", org="Northwind Group", sector="financial", size="lt50", hq="cn")
    eight = press(
        seven,
        "Create my policy 📜",
        laws="cn",
        standards="iso42001",
        owner="CRO",
        approver="board",
        iso_months="12",
    )
    nine = press(eight, "⭐ Compare plans")
    ten = press(nine, "🚀 Start 14-day Pro trial")
    eleven = press(ten, "⚙️ Set up your team and channels")
    twelve = press(eleven, "Next ➡️", compliance="aad-2", default_role="viewer")
    thirteen = press(twelve, "Review ✅", remind="30,7,1", digest="monday", privacy="private")
    fourteen = press(thirteen, "🚀 Finish setup")
    welcome = posts.call_args.args[3]["attachments"][0]["content"]
    briefing = press(fourteen, "🗺️ Region briefing")
    nineteen = press(briefing, "➕ Register AI system")
    twenty = assess(nineteen)
    twentyone = press(twenty, "🧾 Record evidence")
    twentytwo = press(
        twentyone, "Save ✅", ev_control="TRN-01", ev_status="implemented", ev_note="Live"
    )
    tasks = press(twentytwo, "📋 My tasks")
    gaps = press(tasks, "🎯 See all gaps")
    report = press(gaps, "📊 Compliance report")
    iso = press(report, "🏅 ISO 42001 readiness")
    library = press(welcome, "📚 Regulation library")

    titles = [
        title(card)
        for card in (one, two, three, four, five, six, seven, eight, nine, ten, eleven, twelve)
    ]
    assert titles == [
        "What iso42001ready will be able to do",
        "Where do you build, sell or use AI?",
        "Try iso42001ready as your team would",
        "iso42001ready is asking to join Northwind Group",
        "iso42001ready is installed",
        "Tell iso42001ready about your organisation",
        "Pick what your AI policy covers",
        "Your AI governance policy is ready",
        "Compliance tracking is part of iso42001ready Pro",
        "Your 14-day Pro trial has started",
        "Who should be involved?",
        "How should we keep you posted?",
    ]
    assert [
        title(card)
        for card in (
            thirteen,
            fourteen,
            welcome,
            briefing,
            nineteen,
            twenty,
            twentyone,
            twentytwo,
            tasks,
            gaps,
            report,
            iso,
            library,
        )
    ] == [
        "Check your setup",
        "Your AI compliance hub is open",
        "Welcome to your AI compliance hub",
        "What applies where you operate",
        "Register an AI system",
        "CV Screening Assistant",
        "Record evidence",
        "Evidence saved",
        "What to do next",
        "Next best actions",
        "Compliance report",
        "Are you ready for certification?",
        "Regulation library",
    ]
    # Back always returns to the screen before.
    pairs = [
        (two, one),
        (three, two),
        (four, three),
        (seven, six),
        (twelve, eleven),
        (thirteen, twelve),
        (gaps, tasks),
        (report, gaps),
        (iso, report),
    ]
    for card, before in pairs:
        assert title(press(card, "← Back")) == title(before)
    # Back from the assessment opens the saved system's answers to change.
    assert title(press(twenty, "← Back")) == "Edit CV Screening Assistant"

    saved = stored()
    assert saved["signup"]["org"] == "Northwind Group" and saved["setup"]["sector"] == "financial"
    assert saved["team_setup"]["default_role"] == "viewer" and saved["pro_trial"]
    assert [s["name"] for s in saved["systems"]] == ["CV Screening Assistant"]
    assert [(e["control"], e["status"]) for e in saved["evidence"]] == [("TRN-01", "implemented")]
    signup = TeamsSignup.objects.get(tenant_id=TENANT)
    assert signup.step == 15 and signup.completed
    assert signup.systems_count == 1 and signup.evidence_count == 1 and signup.report_viewed_at


# --- review, the AI system register, files and the daily job (screens 42 to 44) ---------


def high_risk_system():
    """An EU hiring system (high risk) owned by Sam, waiting for review."""
    return assess(register(), sys_regions="eu", sys_owner="aad-2")


def test_review_approve_tells_the_owner(team):
    high_risk_system()
    with_dashboard()  # where the owner is found for the 1:1 message
    review = press(press(full_setup(), "🚀 Finish setup"), "🗂️ Your AI systems")
    review = press(review, "🔎 CV Screening Assistant")  # in review: the row opens the review
    assert title(review) == "Review needed: CV Screening Assistant"
    body = texts(review)
    assert "Approve it, or say what needs to change." in body
    assert '"title": "Business owner", "value": "Sam Lee"' in body
    assert "**EU AI Act** · High risk" in body and "Influences decisions about" in body
    assert "Sam Lee will get this note." in body
    with patch("apps.teams_bot.bot_api.send_personal") as dm:
        approved = press(review, "✅ Approve")
    assert title(approved) == "CV Screening Assistant is approved"
    assert "Approved by Priya Sharma. Sam Lee has been told." in texts(approved)
    service_url, tenant, channel, aad, message = dm.call_args.args
    assert (aad, tenant) == ("aad-2", TENANT)
    outcome = message["attachments"][0]["content"]  # the review outcome (screen 45)
    assert title(outcome) == "CV Screening Assistant was approved"
    assert "Sent to Sam Lee, the business owner." in texts(outcome)
    [system] = stored()["systems"]
    assert system["review"]["status"] == "approved" and system["review"]["by"]["aad"] == "aad-1"
    assert [h["status"] for h in system["review_history"]] == ["approved"]
    signup = TeamsSignup.objects.get(tenant_id=TENANT)
    assert signup.reviews_decided == 1 and signup.last_review_at


def test_request_changes_needs_a_note_and_review_again_reopens(team):
    high_risk_system()
    register_card = press(press(full_setup(), "🚀 Finish setup"), "🗂️ Your AI systems")
    review = press(register_card, "🔎 CV Screening Assistant")
    again = press(review, "📨 Send", review_note="  ")
    assert "Say what needs to change first." in texts(again)
    with patch("apps.teams_bot.bot_api.send_personal", side_effect=Exception("no 1:1")):
        with patch("apps.teams_bot.bot_api.post_to_channel") as channel:
            TeamsWorkspace.objects.filter(tenant_id=TENANT).update(
                dashboard_channel_id="19:dash@thread"
            )
            changed = press(review, "📨 Send", review_note="Add a human check")
    assert title(changed) == "Changes requested: CV Screening Assistant"
    assert "“Add a human check”" in texts(changed)
    # The 1:1 message failed, so the outcome went to the channel.
    posted = channel.call_args.args[3]["attachments"][0]["content"]
    assert title(posted) == "CV Screening Assistant needs changes"
    assert "“Add a human check”" in texts(posted)
    reopened = press(changed, "↺ Review again")
    assert title(reopened) == "Review needed: CV Screening Assistant"
    [system] = stored()["systems"]
    assert [h["status"] for h in system["review_history"]] == ["changes", "pending"]


def test_only_admins_and_compliance_decide(team):
    high_risk_system()
    TeamsWorkspace.objects.filter(tenant_id=TENANT).update(
        onboarding={
            **stored(),
            "team_setup": {"admins": [{"aad": "aad-3", "name": "Alex Chen"}], "compliance": []},
        }
    )
    onboarding._forget()  # the team was changed straight in the database
    card = onboarding.review_card(
        onboarding._rehydrate({"tenant": TENANT, "aad": "aad-1", "name": "Priya Sharma"})
    )
    assert "Only an admin or the compliance team can approve" in texts(card)
    assert "✅ Approve" not in body_buttons(card)


def test_register_lists_filters_searches_and_downloads(team):
    assess(register(), sys_name="=HYPERLINK(1)", sys_decisions="", sys_regions="cn")
    high_risk_system()
    card = press(press(full_setup(), "🚀 Finish setup"), "🗂️ Your AI systems")
    body = texts(card)
    assert title(card) == "Your AI systems"
    assert "2 systems in the register, 1 high risk." in body
    assert body_buttons(card)[:4] == [
        "● All (2)",
        "High risk (1)",
        "In review (1)",
        "Changes requested (0)",
    ]
    high = press(card, "High risk (1)")
    rows = [t for t in body_buttons(high) if t.startswith("🔎 ") and t != "🔎 Search"]
    assert rows == ["🔎 CV Screening Assistant"]
    found = press(card, "🔎 Search", sys_find="hyperlink")
    assert [t for t in body_buttons(found) if t.startswith("🔎 ") and t != "🔎 Search"] == [
        "🔎 =HYPERLINK(1)"
    ]
    none = press(card, "🔎 Search", sys_find="nothing")
    assert "No AI system matches." in texts(none)

    csv = open_link(link(card, "⬇️ Download the register")).content.decode("utf-8-sig")
    assert csv.startswith('"System","What it does","Owner"')
    assert '"\'=HYPERLINK(1)"' in csv  # a formula is never run in Excel
    assert '"CV Screening Assistant"' in csv and '"High risk"' in csv and '"In review"' in csv
    assert TeamsSignup.objects.get(tenant_id=TENANT).register_downloaded_at


def test_an_empty_register_offers_to_register(team):
    card = press(press(full_setup(), "🚀 Finish setup"), "🗂️ Your AI systems")
    assert "No AI systems yet" in texts(card)
    assert title(press(card, "➕ Register AI system")) == "Register an AI system"


def test_calendar_file_has_every_date_with_reminders(team):
    from datetime import date

    press(full_setup(), "🚀 Finish setup")  # reminders 30 and 7 days before
    with patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 6, 1)):
        card = onboarding.deadlines_card(onboarding._rehydrate({"tenant": TENANT}))
        ics = open_link(link(card, "📅 Add to my calendar")).content.decode()
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "DTSTART;VALUE=DATE:20250901" in ics and "TRIGGER:-P30D" in ics
    assert "TRIGGER:-P7D" in ics and "TRIGGER:-P1D" not in ics
    assert TeamsSignup.objects.get(tenant_id=TENANT).calendar_downloaded_at


def daily_workspace(**team):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT,
        team_id="team-1",
        status="ready",
        dashboard_channel_id="19:dash@thread",
        onboarding={
            "service_url": SERVICE,
            "setup": {"org": "Northwind Group", "regions": ["cn"]},
            "team_setup": {"reminders": ["30"], "digest": "none", **team},
        },
    )


def test_daily_job_posts_each_reminder_once(db):
    from datetime import date

    daily_workspace()
    with (
        patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 8, 2)),
        patch("apps.teams_bot.bot_api.post_to_channel") as post,
    ):
        assert onboarding.run_daily() == {"reminders": 1, "digests": 0, "law_updates": 0}
        assert onboarding.run_daily() == {"reminders": 0, "digests": 0, "law_updates": 0}
    card = post.call_args.args[3]["attachments"][0]["content"]
    assert title(card) == "China AI rules: 30 days to go"
    assert post.call_args.args[2] == "19:dash@thread"
    assert TeamsSignup.objects.get(tenant_id=TENANT).last_reminder_at


def test_daily_job_posts_the_digest_on_its_day(db):
    from datetime import date

    daily_workspace(digest="monday", reminders=[])
    with (
        patch("apps.teams_bot.bot_api.post_to_channel") as post,
    ):
        with patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 8, 3)):
            assert onboarding.run_daily()["digests"] == 0  # a Sunday
        with patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 8, 4)):
            assert onboarding.run_daily()["digests"] == 1
            assert onboarding.run_daily()["digests"] == 0
    assert title(post.call_args.args[3]["attachments"][0]["content"]) == (
        "Your week in AI compliance"
    )


def test_daily_endpoint_needs_the_secret(db, settings):
    settings.CRON_TOKEN = ""
    assert Client().post("/api/v1/teams/cron/daily/").status_code == 403  # switched off
    settings.CRON_TOKEN = "s3cret"
    assert Client().post("/api/v1/teams/cron/daily/", HTTP_X_CRON_TOKEN="wrong").status_code == 403
    with patch("apps.teams_bot.onboarding.run_daily", return_value={"reminders": 2, "digests": 1}):
        res = Client().post("/api/v1/teams/cron/daily/", HTTP_X_CRON_TOKEN="s3cret")
    assert res.status_code == 200 and res.json() == {"reminders": 2, "digests": 1}


def test_personal_message_finds_the_member_and_opens_a_chat(no_personal_chats):
    from apps.teams_bot import bot_api

    calls = []

    def connector(method, service_url, path, payload):
        calls.append((method, path, payload))
        if method == "GET":
            return [{"id": "29:sam", "aadObjectId": "aad-2"}]
        if path == "":
            return {"id": "a:chat"}
        return {}

    send = no_personal_chats.real
    with patch("apps.teams_bot.bot_api._connector", connector):
        send(SERVICE, TENANT, "19:dash@thread", "aad-2", {"text": "hi"})
        with pytest.raises(bot_api.BotApiError):
            send(SERVICE, TENANT, "19:dash@thread", "aad-9", {"text": "hi"})
    assert calls[1][2]["members"] == [{"id": "29:sam"}] and calls[1][2]["tenantId"] == TENANT
    assert calls[2][:2] == ("POST", "/a%3Achat/activities")


# --- the tables: ai_systems, ai_evidence, ai_reviews, team_members ----------------------


def test_systems_evidence_and_people_live_in_their_own_tables(team):
    from apps.teams_bot.models import AIEvidence, AIReview, AISystem, TeamMember

    press(full_setup(), "🚀 Finish setup")  # Sam on compliance, Alex an owner
    twenty = high_risk_system()
    press(press(twenty, "🧾 Record evidence"), "Save ✅", ev_control="IMP-01", ev_status="planned")
    review = press(
        press(press(full_setup(), "🚀 Finish setup"), "🗂️ Your AI systems"),
        "🔎 CV Screening Assistant",
    )
    press(review, "✅ Approve")

    [system] = AISystem.objects.filter(tenant_id=TENANT)
    assert system.name == "CV Screening Assistant" and system.owner_name == "Sam Lee"
    assert system.review_status == "approved" and system.data["regions"] == ["eu"]
    [record] = AIEvidence.objects.filter(tenant_id=TENANT)
    assert (record.control, record.status, record.system_id) == (
        "IMP-01",
        "planned",
        system.system_id,
    )
    [decision] = AIReview.objects.filter(tenant_id=TENANT)
    assert decision.status == "approved" and decision.message.startswith("✅ **CV Screening")
    roles = {m.name: m.role for m in TeamMember.objects.filter(tenant_id=TENANT)}
    assert roles == {"Priya Sharma": "admins", "Sam Lee": "compliance", "Alex Chen": "owners"}
    # The workspace no longer holds the lists; the cards still read them as before.
    raw = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding
    assert "systems" not in raw and "evidence" not in raw and "compliance" not in raw["team_setup"]
    assert [s["name"] for s in stored()["systems"]] == ["CV Screening Assistant"]


def test_migration_copies_saved_lists_into_the_tables(db):
    import importlib

    from django.apps import apps as django_apps

    from apps.teams_bot.models import AIEvidence, AISystem, TeamMember

    TeamsWorkspace.objects.create(
        tenant_id=TENANT,
        onboarding={
            "systems": [{"id": "s1", "name": "Chatbot", "owner_name": "Sam"}],
            "evidence": [{"control": "GOV-02", "system": "", "status": "implemented"}],
            "team_setup": {"digest": "monday", "compliance": [{"aad": "aad-2", "name": "Sam"}]},
        },
    )
    migration = importlib.import_module("apps.teams_bot.migrations.0012_copy_into_tables")
    migration.copy_into_tables(django_apps, None)
    assert AISystem.objects.get(tenant_id=TENANT).name == "Chatbot"
    assert AIEvidence.objects.get(tenant_id=TENANT).status == "implemented"
    assert TeamMember.objects.get(tenant_id=TENANT).role == "compliance"
    raw = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding
    assert raw["before_tables"]["systems"][0]["name"] == "Chatbot"  # kept, nothing lost
    assert raw["team_setup"] == {"digest": "monday"} and "systems" not in raw
    assert stored()["team_setup"]["compliance"] == [{"aad": "aad-2", "name": "Sam"}]


# --- roles, plans and screens 45 to 54 ----------------------------------------------------
# After full_setup: Priya (aad-1) is an admin, Sam (aad-2) on compliance, Alex (aad-3) a
# contributor, and everyone else a viewer.

BOB = ("aad-9", "Bob Viewer")
ALEX = ("aad-3", "Alex Chen")


def hub():
    return press(full_setup(), "🚀 Finish setup")


def buttons_all(card):
    return [*buttons(card), *[t for t in body_buttons(card) if t]]


def test_a_viewer_asks_for_access_and_an_admin_gives_it(team, no_personal_chats):
    from apps.teams_bot.models import AccessRequest, TeamMember

    with_dashboard()  # where 1:1 messages find people
    fourteen = hub()
    needed = press(fourteen, "➕ Register AI system", as_user=BOB)
    assert title(needed) == "That needs the Contributor role"
    assert '"title": "Who decides", "value": "Priya Sharma"' in texts(needed)
    sent = press(needed, "🙋 Request access", as_user=BOB)
    assert title(sent) == "Your request was sent"
    [req] = AccessRequest.objects.filter(tenant_id=TENANT)
    assert (req.aad, req.need, req.status) == ("aad-9", "owners", "pending")
    assert no_personal_chats.call_args.args[3] == "aad-1"  # the admin is told
    press(needed, "🙋 Request access", as_user=BOB)  # asking twice makes one request
    assert AccessRequest.objects.filter(tenant_id=TENANT).count() == 1

    people = press(press(fourteen, "⚙️ Settings"), "👥 People and roles")
    requests = press(people, "🔑 Access requests")
    assert title(requests) == "Access requests" and "One person is waiting" in texts(requests)
    given = press(requests, "✅ Give Contributor")
    assert "Bob Viewer now has the Contributor role and has been told." in texts(given)
    assert TeamMember.objects.get(tenant_id=TENANT, aad="aad-9").role == "owners"
    assert no_personal_chats.call_args.args[3] == "aad-9"
    assert title(press(fourteen, "➕ Register AI system", as_user=BOB)) == "Register an AI system"

    undone = press(given, "↩️ Undo")
    assert "One person is waiting" in texts(undone)
    assert not TeamMember.objects.filter(tenant_id=TENANT, aad="aad-9").exists()
    declined = press(undone, "Decline")
    assert "Declined. Bob Viewer stays a Viewer." in texts(declined)
    again = press(fourteen, "➕ Register AI system", as_user=BOB)
    assert "An admin declined this request" in texts(again)
    assert "Ask again" in buttons_all(again)


def test_the_card_does_not_decide_who_presses(team):
    fourteen = hub()  # made for Priya, the admin
    assert title(press(fourteen, "⚙️ Settings", as_user=BOB)) == "That needs the Admin role"


def test_a_contributor_has_a_home_not_the_control_panel(team):
    hub()
    assess(register(), sys_owner="aad-3")
    home = onboarding.home_card(
        onboarding._rehydrate({"tenant": TENANT, "aad": "aad-3", "name": "Alex Chen"})
    )
    body = texts(home)
    assert title(home) == "Hi Alex Chen" and "You are a Contributor" in body
    assert "**CV Screening Assistant**" in body and "DO THIS NEXT" in body
    assert "Review high-risk AI systems" in body and "Open the control panel" in body
    panel = press(home, "🔒 Open the control panel", as_user=ALEX)
    assert title(panel) == "That needs the Compliance role"


def test_the_control_panel_for_admins(team):
    panel = press(hub(), "🧭 Control panel")
    assert title(panel) == "Control panel"
    body = texts(panel)
    assert '"text": "People"' in body and '"text": "Waiting for you"' in body
    assert "Team setup is not finished" not in body
    manage = [t for t in body_buttons(panel) if t and t.startswith("🧭 ")]
    assert len(manage) == 8
    assert title(press(panel, "🧭 AI systems")) == "Your AI systems"


def test_welcome_message_for_each_role(team):
    people = press(press(hub(), "⚙️ Settings"), "👥 People and roles")
    welcome = press(people, "👋 Welcome message")
    assert title(welcome) == "Welcome to Northwind Group's AI compliance hub"
    assert "Hi Priya Sharma, you are an Admin" in texts(welcome)
    alex = press(welcome, "👀 Preview", person="aad-3")
    assert "Hi Alex Chen, you are a Contributor" in texts(alex)
    assert "🔒 Review high-risk AI systems · needs a higher role" in texts(alex)


def test_free_plan_keeps_pro_features_locked(db):
    TeamsWorkspace.objects.create(
        tenant_id=TENANT,
        team_id="team-1",
        status="ready",
        onboarding={"signup": {"plan": "free", "org": "Northwind Group", "regions": ["cn"]}},
    )
    locked = register()
    assert title(locked) == "The AI system register is part of Pro"
    assert "Only an admin can start the trial." in texts(locked)
    free = onboarding.free_plan_card(onboarding._rehydrate({"tenant": TENANT}))
    assert title(free) == "Your Free plan" and "Create your AI policy" in texts(free)
    assert len([t for t in body_buttons(free) if t and t.startswith("🔒 ")]) == 4
    trial = press(locked, "🚀 Start 14-day Pro trial")
    assert title(trial) == "Your 14-day Pro trial has started"
    assert title(register()) == "Register an AI system"  # unlocked now


def test_review_outcome_and_sending_again(team, no_personal_chats):
    with_dashboard()  # where 1:1 messages find people
    high_risk_system()
    review = press(press(hub(), "🗂️ Your AI systems"), "🔎 CV Screening Assistant")
    press(review, "📨 Send", review_note="Add a human check")
    outcome = no_personal_chats.call_args.args[4]["attachments"][0]["content"]
    assert title(outcome) == "CV Screening Assistant needs changes"
    assert "Returned to Sam Lee, the business owner." in texts(outcome)
    assert "WHAT NEEDS TO CHANGE" in texts(outcome) and "Add a human check" in texts(outcome)
    again = press(outcome, "📨 Send for review again", as_user=("aad-2", "Sam Lee"))
    assert title(again) == "CV Screening Assistant is in review"
    assert stored()["systems"][0]["review"]["status"] == "pending"


def test_approve_with_a_message_to_the_owner(team, no_personal_chats):
    from apps.teams_bot.models import AIReview

    with_dashboard()  # where 1:1 messages find people
    high_risk_system()
    review = press(press(hub(), "🗂️ Your AI systems"), "🔎 CV Screening Assistant")
    press(review, "✅ Approve", owner_message="Thanks, all good")
    outcome = no_personal_chats.call_args.args[4]["attachments"][0]["content"]
    assert "Thanks, all good" in texts(outcome)
    assert AIReview.objects.get(tenant_id=TENANT).message.endswith("Thanks, all good")


def test_law_updates_are_posted_once_when_the_library_changes(db):
    from datetime import date

    from apps.teams_bot import regulations

    daily_workspace(reminders=[])
    with (
        patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 8, 2)),
        patch("apps.teams_bot.bot_api.post_to_channel") as post,
    ):
        assert onboarding.run_daily()["law_updates"] == 0  # first look: nothing to compare
        law = regulations.BY_CODE["cn-genai-measures"]
        with patch.dict(law, {"summary": "A new summary"}):
            assert onboarding.run_daily()["law_updates"] == 1
            assert onboarding.run_daily()["law_updates"] == 0
    card = post.call_args.args[3]["attachments"][0]["content"]
    assert title(card) == "China AI rules was updated"
    assert '"title": "What changed", "value": "summary"' in texts(card)


def test_control_catalogue_filters_and_opens_a_control(team):
    controls = press(hub(), "🧩 Control catalogue")
    assert title(controls) == "Control catalogue"
    assert "29 controls that cover every law at once." in texts(controls)
    need = press(controls, "Needs evidence")
    assert "● Needs evidence" in body_buttons(need)
    opened = press(controls, "🧩 AI policy & acceptable-use standard")
    assert '"title": "ISO 42001", "value": "Cl. 5, A.2, A.9"' in texts(opened)
    form = press(opened, "Record evidence")
    assert find_input(form, "ev_control")["value"] == "GOV-02"
    found = press(controls, "🔎 Search", ctl_find="nothing-like-this")
    assert "No control matches." in texts(found)
