import json
import re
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
    in_body = [a for b in card["body"] if b.get("type") == "ActionSet" for a in b["actions"]]
    action = next(a for a in [*card["actions"], *in_body] if a["title"] == title)
    data = {**action["data"]}
    if action.get("associatedInputs") != "none":
        data.update(inputs)
    activity = {
        "type": "invoke",
        "name": "adaptiveCard/action",
        "serviceUrl": SERVICE,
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
    assert title(card) == "What gaic.now will be able to do"
    assert "Create the GAIC Dashboard channel" in texts(card)
    assert "GAIC Alerts" not in texts(card)
    assert buttons(card) == ["Looks good, continue →"]


def test_screen_one_follows_the_welcome_card_design(client):
    card = onboarding.first_card()
    hero = card["body"][0]
    assert hero["backgroundImage"]["url"].endswith("/api/v1/teams/art/hero.png")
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
        "step-done",
        "party",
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
    assert "Pro trial · Everything, free for 14 days" in texts(two)

    three = screen_three()
    assert title(three) == "Try gaic.now as your team would"
    # No chat-app or regions questions on screen 3: only plan and organisation.
    assert re.findall(r'"id": "(\w+)"', texts(three)) == ["plan", "org", "agree"]
    assert "Where does your team chat?" not in texts(three)
    assert "Where do you build" not in texts(three)

    four = screen_four()
    assert title(four) == "gaic.now is asking to join Northwind Group"
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding == {}  # nothing saved yet

    five = press(four, "Accept ✓")
    assert title(five) == "gaic.now is installed"
    assert "Hi **Priya Sharma**!" in texts(five)
    assert "CN China, IN India" in texts(five)
    assert "Pro trial" in texts(five)
    assert buttons(five) == ["⏩ Use defaults", "🚀 Start"]

    saved = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding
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
    assert title(again) == "Try gaic.now as your team would"
    assert "Enter your organisation name." in texts(again)


def test_back_goes_to_the_previous_screen(db):
    assert title(press(screen_two(db), "← Back")) == "What gaic.now will be able to do"
    four = screen_four()
    assert four["actions"][0]["title"] == "← Back"
    back = press(four, "← Back")
    assert title(back) == "Try gaic.now as your team would"
    org = next(b for b in back["body"] if b.get("id") == "org")
    assert org["value"] == "Northwind Group"


def value_of(card, input_id):
    return next(b for b in card["body"] if b.get("id") == input_id)["value"]


def test_start_opens_setup_one_prefilled_from_sign_up(db):
    six = press(press(screen_four(), "Accept ✓"), "🚀 Start")
    assert "setup · 1 of 2" in texts(six)
    assert value_of(six, "org") == "Northwind Group"
    assert value_of(six, "regions") == "cn,in"
    assert value_of(six, "hq") == "cn"
    assert value_of(six, "sector") == "technology" and value_of(six, "size") == "50-249"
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
    assert buttons(eight) == [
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
    eight = press(press(screen_four(), "Accept ✓"), "⏩ Use defaults")
    assert title(eight) == "Your policy is written. Pro makes it happen."

    saved = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding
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
                {"userId": "aad-1", "displayName": "Priya Sharma"},
                {"userId": "aad-2", "displayName": "Sam Lee"},
                {"userId": "aad-3", "displayName": "Alex Chen"},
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
    assert "Compliance tracking is part of gaic.now Pro." in texts(nine)
    assert "ISO/IEC 42001 certification readiness" in texts(nine)
    assert buttons(nine) == ["🚀 Start 14-day Pro trial", "📜 My AI policy"]
    back = press(nine, "📜 My AI policy")
    assert title(back) == "Your policy is written. Pro makes it happen."


def test_start_trial_shows_trial_started_and_saves_end_date(team):
    ten = trial_started()
    trial = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["pro_trial"]
    assert trial["name"] == "Priya Sharma" and trial["started_at"]
    assert f"(until {trial['ends_on']})" in texts(ten)
    assert buttons(ten) == [
        "⚙️ Set up your team and channels",
        "➕ Register AI system",
        "🏅 ISO 42001 readiness",
    ]
    # Starting again (e.g. from Compare plans) keeps the first trial and its end date.
    again = press(press(policy_written(), "⭐ Compare plans"), "🚀 Start 14-day Pro trial")
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["pro_trial"] == trial
    assert f"(until {trial['ends_on']})" in texts(again)


def test_trial_card_opens_iso_readiness(team):
    after = press(trial_started(), "🏅 ISO 42001 readiness")
    assert "ISO/IEC 42001 certification readiness" in texts(after)


def test_people_lists_the_team_members(team):
    eleven = press(trial_started(), "⚙️ Set up your team and channels")
    assert "setup · 3 of 4" in texts(eleven)
    compliance = next(b for b in eleven["body"] if b.get("id") == "compliance")
    assert [c["title"] for c in compliance["choices"]] == [
        "@Alex Chen",
        "@Priya Sharma (you)",
        "@Sam Lee",
    ]
    assert value_of(eleven, "default_role") == "contributor"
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
        twelve, "Review ✅", reminders="30,7", digest="friday", privacy="public", welcome="false"
    )


def test_alerts_defaults_match_the_design(team):
    eleven = press(trial_started(), "⚙️ Set up your team and channels")
    twelve = press(
        eleven, "Next ➡️", compliance="", owners="", viewers="", default_role="contributor"
    )
    assert "setup · 4 of 4" in texts(twelve)
    assert value_of(twelve, "reminders") == "30,7,1"
    assert value_of(twelve, "digest") == "monday"
    assert value_of(twelve, "privacy") == "private"
    assert value_of(twelve, "welcome") == "true"


def test_summary_shows_everything_chosen(team):
    thirteen = full_setup()
    assert title(thirteen) == "✅ Check your setup"
    body = texts(thirteen)
    assert "Northwind Group" in body and "HQ 🇨🇳 China" in body
    assert "🛡️ Compliance: Sam Lee" in body  # unknown ids dropped
    assert "🧑‍💻 Owners: Alex Chen" in body and "👀 Viewers: _Nobody yet_" in body
    assert "Everyone else: viewer" in body
    assert "Reminders 30d, 7d · digest Friday · channels public · welcome messages off" in body
    assert "#gaic-governance" not in body  # those channels are not created


def test_edit_from_summary_returns_to_summary(team):
    people = press(full_setup(), "✏️ People")
    assert buttons(people)[0] == "Save ✅"
    back = press(
        people, "Save ✅", compliance="aad-1", owners="", viewers="", default_role="viewer"
    )
    assert title(back) == "✅ Check your setup"
    assert "🛡️ Compliance: Priya Sharma" in texts(back)

    organisation = press(back, "✏️ Organisation")
    again = press(
        organisation, "Save ✅", org="", sector="technology", size="lt50", hq="cn", regions="cn"
    )
    assert "Enter your organisation name." in texts(again)  # still validated


def test_finish_saves_team_setup_and_shows_control_panel(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    assert title(fourteen) == "Your AI compliance hub"
    body = texts(fourteen)
    assert "Control panel" in body and "Northwind Group" in body
    assert "Starter checklist · 0 of 7" in body and "Label AI-generated content" in body
    assert "☐ Approve your AI policy" in body
    assert "You are Admin" in body
    people_tile = '"text": "3"'  # Priya (admin), Sam, Alex
    assert people_tile in body

    saved = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["team_setup"]
    assert saved["compliance"] == [{"aad": "aad-2", "name": "Sam Lee"}]
    assert saved["owners"] == [{"aad": "aad-3", "name": "Alex Chen"}]
    assert saved["viewers"] == [] and saved["default_role"] == "viewer"
    assert saved["reminders"] == ["30", "7"] and saved["digest"] == "friday"
    assert saved["privacy"] == "public" and saved["welcome"] is False
    assert saved["admins"][0]["name"] == "Priya Sharma" and saved["finished_at"]


def test_control_panel_buttons(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    settings_card = press(fourteen, "⚙️ Settings")
    assert title(settings_card) == "⚙️ Settings"
    assert "Compliance by region" in texts(press(fourteen, "🌍 Region reports"))
    assert "Compliance level" in texts(press(fourteen, "📊 Compliance report"))
    assert "certification readiness" in texts(press(fourteen, "🏅 ISO 42001 readiness"))
    assert title(press(fourteen, "📜 AI policy")) == "Your AI governance policy"
    people = press(fourteen, "👥 People and roles")
    assert title(people) == "👥 People and roles"


def test_people_fall_back_to_just_you_when_graph_fails(db):
    TeamsWorkspace.objects.create(tenant_id=TENANT, team_id="team-1", status="ready")
    with patch("apps.teams_bot.onboarding.bot_api.graph", return_value=Members(status=403)):
        eleven = press(trial_started(), "⚙️ Set up your team and channels")
    compliance = next(b for b in eleven["body"] if b.get("id") == "compliance")
    assert [c["title"] for c in compliance["choices"]] == ["@Priya Sharma (you)"]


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


def test_finishing_setup_posts_the_three_welcome_cards_once(team, posts):
    with_dashboard()
    thirteen = full_setup()
    press(thirteen, "🚀 Finish setup")

    cards = [call.args[3]["attachments"][0]["content"] for call in posts.call_args_list]
    assert [call.args[2] for call in posts.call_args_list] == ["19:dash@thread"] * 3
    assert "Welcome to your AI compliance hub!" in texts(cards[0])
    assert "Northwind Group" in texts(cards[0])
    assert buttons(cards[0]) == [
        "➕ Register AI system",
        "📊 Compliance report",
        "📚 Regulation library",
    ]
    assert "deadline reminders" in texts(cards[1])
    assert buttons(cards[1]) == ["⏰ Upcoming deadlines"]
    assert "Compliance reports land here." in texts(cards[2])
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["welcome_posted_at"]

    press(thirteen, "🚀 Finish setup")  # finishing again, e.g. after an edit
    assert posts.call_count == 3


def test_welcome_card_buttons_open_the_compliance_report(team, posts):
    card = onboarding.governance_welcome_card({"org": "Northwind Group"})
    after = press(card, "📊 Compliance report")
    assert "Compliance report" in texts(after) and "Northwind Group" in texts(after)

    after = press(onboarding.reports_welcome_card({}), "📊 Compliance report")
    assert "Compliance level" in texts(after)


def test_no_dashboard_channel_means_no_posts_but_setup_still_finishes(team, posts):
    fourteen = press(full_setup(), "🚀 Finish setup")
    assert title(fourteen) == "Your AI compliance hub"
    posts.assert_not_called()


# --- regulation library (screens 18, 28, 29, 30) ---------------------------------------


def library_state(regions=("cn",)):
    return {"org": "Northwind Group", "regions": list(regions)}


def test_control_panel_opens_region_briefing(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    eighteen = press(fourteen, "🗺️ Region briefing")
    assert title(eighteen) == "What applies where you operate"
    body = texts(eighteen)
    assert "gaic.now tracks 1 law across 1 region, and what to do first." in body
    assert "**China AI rules** · ✅ In force" in body
    assert "☐ Check algorithm filing requirements" in body
    assert buttons(eighteen) == [
        "✅ Start checklist",
        "📚 Regulation library",
        "⏰ Deadlines",
    ]


def test_region_briefing_says_which_regions_are_not_in_the_library_yet():
    card = onboarding.region_briefing_card(library_state(["cn", "in", "eu"]))
    assert "tracks 2 laws across 2 regions" in texts(card)
    assert "Laws for India are being added" in texts(card)


def test_start_checklist_opens_the_starter_checklist(db):
    after = press(onboarding.region_briefing_card(library_state()), "✅ Start checklist")
    assert title(after) == "✅ Starter checklist · 0 of 7 done"


def test_library_lists_laws_and_opens_the_detail(db):
    welcome = onboarding.governance_welcome_card(library_state())
    library = press(welcome, "📚 Regulation library")
    assert title(library) == "Regulation library (15)"
    assert "✅ in force · ⏳ phasing in · 📝 draft · 💡 proposed · 🤝 voluntary" in texts(library)
    assert buttons(library) == []  # the laws' buttons are in the card body

    detail = press(library, "🇨🇳 China AI rules")
    assert title(detail) == "CN · China AI rules"
    body = texts(detail)
    assert "Cyberspace Administration of China (CAC)" in body
    assert "PIPL fines up to RMB 50m" in body
    assert "📅 2023-08-15 – Interim Measures for Generative AI Services" in body
    assert "**Obligations (6)** · mapped to ISO/IEC 42001" in body
    assert "PIPL Art. 24, 55: Transparent and fair automated decisions" in body
    assert "→ ISO A.7.3, A.7.5, 6.1.4" in body

    assert buttons(detail) == []
    back = press(detail, "← Back")
    assert title(back) == "Regulation library (15)"


def test_library_shows_every_law_whatever_the_regions():
    card = onboarding.regulation_library_card(library_state(["in"]))
    assert title(card) == "Regulation library (15)"


def test_unknown_law_code_is_ignored(db):
    library = onboarding.regulation_library_card(library_state())
    action = next(b for b in library["body"] if b.get("type") == "ActionSet")["actions"][1]
    action["data"]["law"] = "not-a-law"
    detail = press(library, "🇦🇪 UAE AI framework")
    assert title(detail) == "KSA · SDAIA RAI Policy"  # the first law in the library


def test_no_deadlines_in_the_next_year(db):
    card = press(onboarding.alerts_welcome_card(library_state()), "⏰ Upcoming deadlines")
    assert "📭 No dated milestones in the next 365 days for your systems." in texts(card)


def test_upcoming_deadlines_are_listed_in_date_order():
    from datetime import date

    with patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 6, 1)):
        card = onboarding.deadlines_card(library_state())
    body = texts(card)
    assert "Upcoming deadlines" in body
    assert body.index("2025-09-01") < body.index("2026-01-01")
    assert "2023-08-15" not in body  # already past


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
    assert "New AI system" in texts(nineteen)
    inputs = {b["id"]: b for b in nineteen["body"] if "id" in b}
    assert list(inputs) == [
        "sys_name",
        "sys_purpose",
        "sys_owner",
        "sys_role",
        "sys_regions",
        "sys_decisions",
        "sys_traits",
        "sys_size",
        "sys_public",
    ]
    assert inputs["sys_name"]["value"] == ""
    assert inputs["sys_owner"]["value"] == "aad-1"  # whoever registers it
    assert [c["title"] for c in inputs["sys_owner"]["choices"]] == [
        "Priya Sharma",
        "Sam Lee",
        "Alex Chen",
    ]
    assert inputs["sys_regions"]["value"] == "cn,in"
    assert len(inputs["sys_regions"]["choices"]) == 18
    assert len(inputs["sys_decisions"]["choices"]) == 12
    assert len(inputs["sys_traits"]["choices"]) == 17
    assert inputs["sys_size"]["value"] == "large" and inputs["sys_role"]["value"] == "deployer"
    assert buttons(nineteen) == ["Assess 🚀"]


def test_register_buttons_on_trial_and_control_panel_open_the_form(team):
    assert "New AI system" in texts(press(trial_started(), "➕ Register AI system"))
    fourteen = press(full_setup(), "🚀 Finish setup")
    assert "New AI system" in texts(press(fourteen, "➕ Register AI system"))


def test_register_needs_a_name_and_a_region(team):
    again = assess(register(), sys_name=" ")
    assert "New AI system" in texts(again) and "Enter the system name." in texts(again)
    again = assess(register(), sys_regions="")
    assert "Pick at least one region." in texts(again)
    assert "systems" not in TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding


def test_assess_saves_the_system_and_shows_the_assessment(team):
    twenty = assess(register())
    body = texts(twenty)
    assert title(twenty) == "CV Screening Assistant"
    assert "Northwind Group" in body and "✓ Registered" in body
    assert "Highest tier: Limited risk · 🔴 At risk" in body
    assert "Assessed against 2 laws in its regions" in body
    # Only the China obligations for these traits (chats, personal data), as in the design.
    assert "**GenAI Measures Art. 9-10, 15**  User agreements" in body
    assert "**PIPL Art. 24, 55**" in body
    assert "Algorithm filing" not in body
    assert "**Cl. 4**  Context of the organisation" in body and "and 14 more" in body
    assert buttons(twenty) == [
        "🧾 Record evidence",
        "🎯 Gaps",
        "📊 Report",
    ]

    [system] = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["systems"]
    assert system["name"] == "CV Screening Assistant" and system["regions"] == ["cn"]
    assert system["owner"] == "aad-2" and system["owner_name"] == "Sam Lee"
    assert system["traits"] == ["personal_data", "chats"]
    assert system["decisions"] == ["employment"] and system["public"] is False
    assert system["registered_by"]["name"] == "Priya Sharma" and system["registered_at"]


def test_pressing_assess_again_updates_the_same_system(team):
    nineteen = register()
    assess(nineteen)
    assess(nineteen, sys_name="CV Screener v2")
    systems = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["systems"]
    assert [s["name"] for s in systems] == ["CV Screener v2"]

    assess(register())  # a new form is a new system
    assert len(TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["systems"]) == 2


def test_assessment_flags_prohibited_practices_and_regions_without_laws(team):
    twenty = assess(register(), sys_regions="cn,in", sys_traits="social_scoring")
    body = texts(twenty)
    assert "Highest tier: ⛔ Possibly prohibited" in body
    assert "⛔ Flagged: Social scoring of people." in body
    assert "Laws for India are being added" in body
    assert "No obligations for this system's traits." in body


def test_owner_must_be_a_team_member(team):
    assess(register(), sys_owner="someone-else")
    [system] = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["systems"]
    assert system["owner"] == "aad-1"


def test_gaps_show_the_next_best_actions(team):
    twentyfour = press(assess(register()), "🎯 Gaps")
    assert title(twentyfour) == "🎯 Next best actions"
    body = texts(twentyfour)
    assert ("**1** 📜 **AI policy & acceptable-use standard** (GOV-02) – Organisation-wide") in body
    assert (
        "**3** 📢 **Transparency notice to users** (TRN-01) – CV Screening Assistant\\n\\n"
        "closes 3 obligation(s): China AI rules, ISO/IEC 42001"
    ) in body
    assert "and 25 more" in body  # 29 controls in all
    assert buttons(twentyfour) == [
        "📋 Work through them",
        "📊 Compliance report",
    ]
    tasks = press(twentyfour, "📋 Work through them")
    assert title(tasks) == "📋 Your next 5 task(s)"


def test_actions_without_china_only_close_iso_obligations(team):
    body = texts(press(assess(register(), sys_regions="eu"), "🎯 Gaps"))
    assert "China AI rules" not in body
    assert "closes 3 obligation(s): EU AI Act, ISO/IEC 42001" in body


# --- evidence, tasks and the starter checklist (screens 21, 22, 23, 27) -----------------


def evidence():
    return TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding.get("evidence", [])


def body_buttons(card):
    return [a["title"] for b in card["body"] if b.get("type") == "ActionSet" for a in b["actions"]]


def test_my_tasks_lists_the_next_five_with_buttons(team):
    twentythree = press(press(assess(register()), "🎯 Gaps"), "📋 Work through them")
    body = texts(twentythree)
    assert "**1** 📜 **AI policy & acceptable-use standard** · Organisation-wide" in body
    assert "**3** 📢 **Transparency notice to users** · CV Screening Assistant" in body
    assert "Closes 3 obligation(s) in China AI rules, ISO/IEC 42001" in body
    assert "**5** 🏛️ **AI governance structure & accountable owner** · Organisation-wide" in body
    assert "Closes 2 obligation(s) in ISO/IEC 42001" in body
    assert "Ranked by how many legal obligations each one closes." in body
    buttons = body_buttons(twentythree)
    assert buttons[:2] == ["1 · 🧾 Record evidence", "1 · ➖ Not applicable"]
    assert len(buttons) == 10


def test_record_evidence_saves_and_leaves_the_task_list(team):
    twentythree = press(press(assess(register()), "🎯 Gaps"), "📋 Work through them")
    twentyone = press(twentythree, "2 · 🧾 Record evidence")
    assert "For **CV Screening Assistant**" in texts(twentyone)
    inputs = {b["id"]: b for b in twentyone["body"] if "id" in b}
    assert list(inputs) == ["ev_control", "ev_status", "ev_link", "ev_note"]
    assert inputs["ev_control"]["value"] == "IMP-01"
    assert len(inputs["ev_control"]["choices"]) == 29
    assert inputs["ev_status"]["value"] == "implemented"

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
    assert buttons(twentytwo) == ["📋 Next task", "🔎 Open assessment"]

    [record] = evidence()
    assert record["control"] == "IMP-01" and record["status"] == "implemented"
    assert record["system_name"] == "CV Screening Assistant" and record["system"]
    assert record["link"] == "https://wiki.example.com/impact-assessment"
    assert record["by"]["name"] == "Priya Sharma" and record["at"]

    tasks = press(twentytwo, "📋 Next task")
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


def test_recording_again_replaces_and_prefills(team):
    twenty = assess(register())
    save = {"ev_control": "IMP-01", "ev_link": "https://x.example/1"}
    press(press(twenty, "🧾 Record evidence"), "Save ✅", ev_status="partial", **save)
    again = press(twenty, "🧾 Record evidence")
    inputs = {b["id"]: b for b in again["body"] if "id" in b}
    assert inputs["ev_status"]["value"] == "partial"
    assert inputs["ev_link"]["value"] == "https://x.example/1"
    press(again, "Save ✅", ev_status="implemented", **save)
    assert [r["status"] for r in evidence()] == ["implemented"]


def test_not_applicable_closes_the_task(team):
    twentythree = press(press(assess(register()), "🎯 Gaps"), "📋 Work through them")
    thirtyfive = press(twentythree, "2 · ➖ Not applicable")
    assert (
        "➖ ⚖️ **Algorithmic / fundamental-rights impact assessment** marked "
        "**not applicable** for CV Screening Assistant."
    ) in texts(thirtyfive)
    assert buttons(thirtyfive) == ["📋 Next task", "🔎 Open assessment"]
    assert [(r["control"], r["status"]) for r in evidence()] == [("IMP-01", "na")]

    after = press(thirtyfive, "📋 Next task")
    assert title(after) == "📋 Your next 5 task(s)"
    assert "Algorithmic / fundamental-rights impact assessment" not in texts(after)


def test_my_tasks_from_control_panel_uses_the_latest_system(team):
    assess(register())
    fourteen = press(full_setup(), "🚀 Finish setup")
    tasks = press(fourteen, "📋 My tasks")
    assert "· CV Screening Assistant" in texts(tasks)


def test_my_tasks_without_a_system_shows_organisation_tasks(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    tasks = press(fourteen, "📋 My tasks")
    assert title(tasks) == "📋 Your next 5 task(s)"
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
    assert buttons(saved) == ["📋 Next task", "✅ Starter checklist"]
    assert evidence()[0]["system"] == ""

    checklist = press(saved, "✅ Starter checklist")
    assert title(checklist) == "✅ Starter checklist · 1 of 7 done"
    # Done items lose their number; the open ones are numbered 1 to 6.
    assert '"✅ Label AI-generated content"' in texts(checklist)
    assert "**6** ❌ Run security assessments" in texts(checklist)

    for _ in range(5):
        marked = press(checklist, "1 · ➖ Not applicable")
        assert buttons(marked) == ["📋 Next task", "✅ Starter checklist"]
        checklist = press(marked, "✅ Starter checklist")
    assert title(checklist) == "✅ Starter checklist · 6 of 7 done"
    # The last item left has plain buttons.
    assert '"❌ Run security assessments for public generative AI"' in texts(checklist)
    assert body_buttons(checklist) == ["🧾 Record evidence", "➖ Not applicable"]

    panel = press(full_setup(), "🚀 Finish setup")
    assert "Starter checklist · 6 of 7" in texts(panel)
    assert "☑ Label AI-generated content" in texts(panel)


def test_every_organisation_has_a_starter_checklist(db):
    card = onboarding.starter_checklist_card(library_state(["global"]))
    assert title(card) == "✅ Starter checklist · 0 of 4 done"
    assert "For your organisation. Each item" in texts(card)
    assert "**1** ❌ Approve your AI policy" in texts(card)
    assert "**4** ❌ Train staff on safe and lawful AI use" in texts(card)


# --- compliance report, ISO 42001 readiness, weekly digest (screens 25, 26, 31) ---------


def fact(name, value):
    return f'"title": "{name}", "value": "{value}"'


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
    body = texts(press(assess(register()), "📊 Report"))
    assert "Compliance report" in body and "Northwind Group" in body
    assert '"text": "0%"' in body and "🔴 At risk" in body
    assert fact("ISO/IEC 42001", "0%") in body and fact("China AI rules", "0%") in body
    assert '"text": "29"' in body  # open gaps: 18 for the system, 11 organisation-wide
    assert "**1** 📜 **AI policy & acceptable-use standard** · Organisation-wide" in body
    assert "Closes 3 legal obligations" in body
    assert "🏅 **ISO/IEC 42001 0%** · Getting started" in body


def test_compliance_report_scores_recorded_evidence(team):
    report = press(with_impact_assessment(), "📊 Report")
    body = texts(report)
    # The impact assessment closes 3 of ISO/IEC 42001's areas and no China duty here.
    assert '"text": "6%"' in body
    assert fact("China AI rules", "0%") in body and fact("ISO/IEC 42001", "7%") in body
    assert '"text": "28"' in body
    assert "**2** 📢 **Transparency notice to users**" in body
    assert "Impact assessment" not in body  # 100%, so not among the weakest areas
    assert fact("Governance", "0%") in body
    assert "🏅 **ISO/IEC 42001 7%** · Getting started" in body
    assert buttons(report) == ["📄 Open full report", "🏅 ISO 42001"]


def test_partly_in_place_counts_half_and_not_applicable_is_left_out(team):
    twenty = assess(register())
    form = press(twenty, "🧾 Record evidence")
    press(form, "Save ✅", ev_control="TRN-01", ev_status="partial", ev_note="Draft notice")
    body = texts(press(twenty, "📊 Report"))
    assert fact("China AI rules", "25%") in body  # half of 1 of its 2 duties

    tasks = press(press(twenty, "🎯 Gaps"), "📋 Work through them")
    press(tasks, "3 · ➖ Not applicable")  # TRN-01 is still listed (partly in place)
    body = texts(press(twenty, "📊 Report"))
    assert fact("China AI rules", "0%") in body  # 0 of 1 once TRN-01 is left out


def test_iso_readiness_by_clause_and_annex(team):
    twentysix = press(press(with_impact_assessment(), "📊 Report"), "🏅 ISO 42001")
    body = texts(twentysix)
    assert '"text": "7%"' in body and "ISO/IEC 42001 certification readiness" in body
    assert fact("4. Context of the organisation", "0%") in body
    assert fact("6. Planning", "25%") in body and fact("8. Operation", "33%") in body
    assert fact("A.5 Assessing impacts of AI systems", "50%") in body
    assert fact("A.10 Third-party and customer relationships", "0%") in body
    assert (
        "**1** 📢 **Transparency notice to users**\\n\\n"
        "ISO Cl. 7, A.8 · also closes duties in 12 laws"
    ) in body
    assert "Certification is granted by an accredited body" in body
    assert buttons(twentysix) == [
        "📄 Statement of Applicability",
        "🧾 Transparency notice to users",
        "🧾 Bias & fairness testing",
    ]
    form = press(twentysix, "🧾 Bias & fairness testing")
    inputs = {b["id"]: b for b in form["body"] if "id" in b}
    assert inputs["ev_control"]["value"] == "FAIR-01"
    assert "For **CV Screening Assistant**" in texts(form)


def test_weekly_digest_message_posts_the_digest(team):
    press(full_setup(), "🚀 Finish setup")
    assess(register())
    activity = {
        "type": "message",
        "id": "act-1",
        "text": "<at>gaic.now</at> digest",
        "serviceUrl": SERVICE,
        "conversation": {"id": "19:dash@thread.tacv2"},
        "channelData": {"tenant": {"id": TENANT}},
    }
    with patch("apps.teams_bot.bot_api.reply") as reply:
        Client().post(URL, json.dumps(activity), content_type="application/json")
    card = reply.call_args.args[2]["attachments"][0]["content"]
    body = texts(card)
    assert "Weekly AI governance digest" in body and "Northwind Group" in body
    assert "Your week in AI governance" in body and "🔴 At risk" in body
    assert "Due in 30 days" in body and "To review" in body
    assert "**1** 📜 **AI policy & acceptable-use standard** · Organisation-wide" in body
    assert "Closes" not in body
    assert buttons(card) == ["📊 Compliance report", "🎯 All gaps"]
    gaps = press(card, "🎯 All gaps")
    assert title(gaps) == "🎯 Next best actions"
    assert "CV Screening Assistant" in texts(gaps)  # the latest registered system


def test_weekly_digest_lists_deadlines_in_the_next_30_days(db):
    from datetime import date

    with patch("apps.teams_bot.onboarding.timezone.localdate", return_value=date(2025, 12, 15)):
        card = onboarding.weekly_digest_card(library_state())
    body = texts(card)
    assert "📅 2026-01-01 – **China AI rules**: Amended Cybersecurity Law" in body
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
    assert title(press(tasks, "← Back")) == "🎯 Next best actions"
    assert title(press(press(tasks, "← Back"), "← Back")) == "CV Screening Assistant"
    # Going back never saves again: the system is saved once.
    press(twenty, "← Back")
    assert len(TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["systems"]) == 1


def test_welcome_posts_and_digest_go_back_to_the_control_panel(team, posts):
    with_dashboard()
    press(full_setup(), "🚀 Finish setup")
    welcome = posts.call_args_list[0].args[3]["attachments"][0]["content"]
    assert welcome["actions"][0]["title"] == "← Back"
    assert title(press(welcome, "← Back")) == "Your AI compliance hub"
    digest = onboarding.digest_for(TENANT)
    assert title(press(digest, "← Back")) == "Your AI compliance hub"


def test_no_open_tasks_and_start_again(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    tasks = press(fourteen, "📋 My tasks")
    assert buttons(tasks) == ["↺ Start the tasks again"]
    for _ in range(11):  # the eleven organisation-wide tasks
        tasks = press(press(tasks, "1 · ➖ Not applicable"), "📋 Next task")
    assert title(tasks) == "🎉 No open tasks."
    assert "Every applicable control has evidence." in texts(tasks)
    assert buttons(tasks) == ["📊 Compliance report", "↺ Start the tasks again"]

    again = press(tasks, "↺ Start the tasks again")
    assert title(again) == "📋 Your next 5 task(s)"
    assert evidence() == []


# --- the full regulation library (updated design, screens 28 and 29) -------------------


def test_library_lists_every_law_with_a_button_each(db):
    library = press(onboarding.governance_welcome_card(library_state()), "📚 Regulation library")
    assert title(library) == "Regulation library (15)"
    body = texts(library)
    assert "📝 **SDAIA RAI Policy** – KSA Saudi Arabia · `sa-rai-policy`" in body
    assert "⏳ **EU AI Act** – EU European Union · `eu-ai-act`" in body
    assert "✅ **Colorado AI Act** – US Colorado · `us-co-ai-act`" in body
    assert "_and 7 more_" in body
    laws = body_buttons(library)
    assert len(laws) == 15
    assert laws[:3] == ["🇸🇦 SDAIA RAI Policy", "🇦🇪 UAE AI framework", "🇪🇺 EU AI Act"]
    assert "🇺🇸 Texas TRAIGA" in laws and "🇨🇳 China AI rules" in laws


def test_law_detail_shows_notes_open_items_and_more_obligations(db):
    library = press(onboarding.governance_welcome_card(library_state()), "📚 Regulation library")
    eu = press(library, "🇪🇺 EU AI Act")
    body = texts(eu)
    assert title(eu) == "EU · EU AI Act"
    assert "European AI Office; national market surveillance authorities" in body
    assert "📅 2025-02-02 – Prohibitions (Art. 5) and AI literacy (Art. 4) apply" in body
    assert "Digital Omnibus" in body
    assert "**Obligations (23)** · mapped to ISO/IEC 42001" in body
    assert "🔹 Art. 4: Ensure sufficient AI literacy of staff → ISO 7.2, 7.3, A.4.6" in body
    assert "_and 16 more_" in body

    sdaia = press(library, "🇸🇦 SDAIA RAI Policy")
    assert "**Open items:** Effective dates and phase-in timetable" in texts(sdaia)
    assert "📅 TBC – Phase 1" in texts(sdaia)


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
    assert "Highest tier: High risk" in body
    assert "**EU AI Act** · High risk" in body and "**China AI rules** · Limited risk" in body
    assert "Assessed against 3 laws in its regions" in body


# --- people and roles, region reports (screens 32, 33, 39, 40) --------------------------


def test_people_and_roles_from_the_control_panel(team):
    fourteen = press(full_setup(), "🚀 Finish setup")
    people = press(fourteen, "👥 People and roles")
    body = texts(people)
    assert title(people) == "👥 People and roles"
    assert "**🔑 Admin** (1)" in body and '"Priya Sharma"' in body
    assert "**🛡️ Compliance** (1)" in body and '"Sam Lee"' in body
    assert "**🧑‍💻 Contributor** (1)" in body and '"Alex Chen"' in body
    assert "**👀 Viewer** (0)" in body and "Nobody yet" in body
    assert "Everyone else who uses gaic.now gets the **viewer** role." in body
    assert buttons(people) == ["➕ Add or change people", "⬅️ Control panel"]
    assert title(press(people, "⬅️ Control panel")) == "Your AI compliance hub"


def test_change_a_persons_role(team, posts):
    with_dashboard()
    people = press(press(full_setup(), "🚀 Finish setup"), "👥 People and roles")
    form = press(people, "➕ Add or change people")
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
    team_setup = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["team_setup"]
    assert [p["name"] for p in team_setup["compliance"]] == ["Sam Lee", "Alex Chen"]
    assert team_setup["owners"] == [] and team_setup["finished_at"]
    welcome = posts.call_args.args[3]
    assert welcome["text"] == "👋 Welcome to gaic.now, Alex Chen!"


def test_people_form_needs_someone_and_keeps_an_admin(team):
    form = press(
        press(press(full_setup(), "🚀 Finish setup"), "👥 People and roles"),
        "➕ Add or change people",
    )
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
    return press(press(full_setup(), "🚀 Finish setup"), "📜 AI policy")


def link(card, title_text):
    action = next(a for a in card["actions"] if a["title"] == title_text)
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
    saved = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["policy_approved"]
    assert saved["name"] == "Priya Sharma" and saved["approver"] == "Board of Directors"


def test_edit_a_policy_section_and_restore_it(team):
    picker = press(ai_policy(), "✏️ Edit a section")
    section = next(b for b in picker["body"] if b.get("id") == "section")
    assert len(section["choices"]) == 16

    form = press(picker, "Next ➡️", section="purpose")
    inputs = {b["id"]: b for b in form["body"] if "id" in b}
    assert inputs["sec_title"]["value"] == "2. Purpose and policy statement"
    assert inputs["b0"]["value"].startswith("Northwind Group will use artificial intelligence")
    assert "adopts AI deliberately" in inputs["b2"]["value"]  # the list, one item per line
    assert "restore" in inputs

    saved = press(
        form,
        "Save and update 📜",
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

    restored = press(form, "Save and update 📜", restore="true")
    assert "is back to the gaic.now text." in texts(restored)
    assert "policy_edits" in TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding
    assert TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["policy_edits"] == {}


def test_document_control_fields_are_edited_one_by_one(team):
    picker = press(ai_policy(), "✏️ Edit a section")
    form = press(picker, "Next ➡️", section="document-control")
    labels = [b["text"] for b in form["body"] if b.get("type") == "TextBlock"]
    assert "🗂️ Policy ID" in labels and "🗂️ Review cycle" in labels
    inputs = {b["id"]: b for b in form["body"] if "id" in b}
    assert inputs["b1_0"]["value"] == "NG-GRP-POL-AI-001"
    press(form, "Save and update 📜", b1_1="Version 1.0", restore="false")
    edit = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["policy_edits"]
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
    setup = TeamsWorkspace.objects.get(tenant_id=TENANT).onboarding["setup"]
    assert setup["owner"] == "Chief Risk Officer" and setup["approver"] == "leadership"
    page = open_link(link(card, "📄 Open the policy")).content.decode()
    assert "Chief Risk Officer" in page and "Senior leadership team" in page
    assert "Claude for Work" in page and "Northwind Shanghai" in page


def test_report_and_iso_open_their_documents(team):
    twenty = assess(register())
    report = press(twenty, "📊 Report")
    assert buttons(report) == ["📄 Open full report", "🏅 ISO 42001"]
    page = open_link(link(report, "📄 Open full report")).content.decode()
    assert "Compliance by regulation" in page and "China AI rules" in page
    assert "Open gaps, best first" in page

    iso = press(report, "🏅 ISO 42001")
    assert buttons(iso)[0] == "📄 Statement of Applicability"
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
        tasks = press(saved, "📋 Next task")
    assert title(press(tasks, "← Back")) == "🎯 Next best actions"


def test_recorded_evidence_closes_an_organisation_task_without_a_system(team):
    """The tester's case: a Global organisation, no AI system, task 2 recorded."""
    tasks = press(press(full_setup(), "🚀 Finish setup"), "📋 My tasks")
    name_of_task_2 = [
        b["text"]
        for b in tasks["body"]
        if b.get("type") == "TextBlock" and b["text"].startswith("**2**")
    ][0]
    form = press(tasks, "2 · 🧾 Record evidence")
    control = next(b for b in form["body"] if b.get("id") == "ev_control")["value"]
    saved = press(
        form,
        "Save ✅",
        ev_control=control,
        ev_status="implemented",
        ev_link="https://wiki.example.com/proof",
    )
    after = press(saved, "📋 Next task")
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
    tasks = press(saved, "📋 Next task")
    first = [
        b["text"]
        for b in tasks["body"]
        if b.get("type") == "TextBlock" and b["text"].startswith("**1**")
    ][0]
    assert first.endswith("· 🟨 Partly in place")


def test_organisation_name_is_marked_required(db):
    three = screen_three()
    org = next(b for b in three["body"] if b.get("id") == "org")
    assert org["isRequired"] is True and org["errorMessage"] == "Enter your organisation name."
    assert "Organisation name (required)" in texts(three)


def test_people_forms_explain_how_to_add_team_members(team):
    TeamsWorkspace.objects.filter(tenant_id=TENANT).update(dashboard_channel_id="19:dash@thread")
    eleven = press(trial_started(), "⚙️ Set up your team and channels")
    assert "Only members of the GAIC.now team are listed." in texts(eleven)
    assert buttons(eleven) == ["Next ➡️", "➕ Add people to the team", "🔄 Refresh list"]
    add = next(a for a in eleven["actions"] if a["title"] == "➕ Add people to the team")
    assert add["type"] == "Action.OpenUrl" and add["url"].startswith("https://teams.microsoft.com/")
    assert "setup · 3 of 4" in texts(press(eleven, "🔄 Refresh list"))

    form = press(
        press(press(full_setup(), "🚀 Finish setup"), "👥 People and roles"),
        "➕ Add or change people",
    )
    assert "Only members of the GAIC.now team are listed." in texts(form)
    assert buttons(form) == ["Save ✅", "➕ Add people to the team", "🔄 Refresh list"]


def test_trial_card_says_what_team_setup_involves(team):
    assert "3 short steps: people, alerts and a summary" in texts(trial_started())


def test_settings_open_the_setup_screens(team):
    settings_card = press(press(full_setup(), "🚀 Finish setup"), "⚙️ Settings")
    assert buttons(settings_card) == [
        "🏢 Organisation",
        "📜 AI policy details",
        "🔔 Alerts and digest",
        "👥 People and roles",
    ]
    organisation = press(settings_card, "🏢 Organisation")
    assert "setup · 1 of 2" in texts(organisation) and buttons(organisation) == ["Save ✅"]
    assert title(press(settings_card, "👥 People and roles")) == "👥 People and roles"
    assert "Your AI policy details" in texts(press(settings_card, "📜 AI policy details"))
