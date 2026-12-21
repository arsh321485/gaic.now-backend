"""
Where an organisation's AI systems, evidence and people are kept: their own tables
(ai_systems, ai_evidence, team_members), read and written here in the shape the Teams
cards use (lists of dicts, and the team setup with its role lists).

Organisations saved before the tables existed kept these lists inside
TeamsWorkspace.onboarding; migration 0012 copied them over. Until it has run, they are
read from there.
"""

from .models import AIEvidence, AISystem, TeamMember, TeamsWorkspace

# The role lists of the team setup, in the order the cards show them.
ROLE_LISTS = ("admins", "compliance", "owners", "viewers")
# Lists that live in their own tables, not in TeamsWorkspace.onboarding.
TABLE_KEYS = ("systems", "evidence")


def systems(tenant_id, onboarding=None):
    rows = list(AISystem.objects.filter(tenant_id=tenant_id).order_by("created_at", "id"))
    if rows:
        return [dict(row.data) for row in rows]
    return list((onboarding or {}).get("systems") or [])


def evidence(tenant_id, onboarding=None):
    rows = list(AIEvidence.objects.filter(tenant_id=tenant_id).order_by("created_at", "id"))
    if rows:
        return [dict(row.data) for row in rows]
    return list((onboarding or {}).get("evidence") or [])


def team_setup(tenant_id, onboarding=None):
    """The team setup: its settings, with each role's people from team_members."""
    setup = dict((onboarding or {}).get("team_setup") or {})
    rows = list(TeamMember.objects.filter(tenant_id=tenant_id).order_by("created_at", "id"))
    if rows:
        for key in ROLE_LISTS:
            setup[key] = [{"aad": r.aad, "name": r.name} for r in rows if r.role == key]
    return setup


def load(tenant_id, onboarding):
    """`onboarding` with the systems, evidence and team setup from their tables."""
    loaded = dict(onboarding)
    loaded["systems"] = systems(tenant_id, onboarding)
    loaded["evidence"] = evidence(tenant_id, onboarding)
    if onboarding.get("team_setup") or TeamMember.objects.filter(tenant_id=tenant_id).exists():
        loaded["team_setup"] = team_setup(tenant_id, onboarding)
    return loaded


def save_systems(tenant_id, items):
    keep = []
    for item in items:
        system_id = item.get("id") or ""
        AISystem.objects.update_or_create(
            tenant_id=tenant_id,
            system_id=system_id,
            defaults={
                "name": (item.get("name") or "")[:80],
                "owner_name": (item.get("owner_name") or "")[:200],
                "review_status": (item.get("review") or {}).get("status") or "",
                "data": item,
            },
        )
        keep.append(system_id)
    AISystem.objects.filter(tenant_id=tenant_id).exclude(system_id__in=keep).delete()


def save_evidence(tenant_id, items):
    keep = set()
    for item in items:
        key = (item.get("control") or "", item.get("system") or "")
        AIEvidence.objects.update_or_create(
            tenant_id=tenant_id,
            control=key[0],
            system_id=key[1],
            defaults={"status": item.get("status") or "", "data": item},
        )
        keep.add(key)
    for row in AIEvidence.objects.filter(tenant_id=tenant_id):
        if (row.control, row.system_id) not in keep:
            row.delete()


def save_team(tenant_id, setup, by=None):
    """
    Save the people of each role list to team_members (one role per person: the
    first list they appear in wins); returns the settings to keep on the workspace.
    """
    seen = {}
    for key in ROLE_LISTS:
        for person in setup.get(key) or []:
            if person.get("aad") and person["aad"] not in seen:
                seen[person["aad"]] = (key, person.get("name") or "")
    current = {m.aad: m for m in TeamMember.objects.filter(tenant_id=tenant_id)}
    for aad, (role, name) in seen.items():
        member = current.get(aad)
        if member:
            if (member.role, member.name) != (role, name or member.name):
                member.role, member.name = role, name or member.name
                member.save(update_fields=["role", "name", "updated_at"])
        else:
            TeamMember.objects.create(
                tenant_id=tenant_id, aad=aad, name=name, role=role, added_by=by or {}
            )
    TeamMember.objects.filter(tenant_id=tenant_id).exclude(aad__in=list(seen)).delete()
    return {k: v for k, v in setup.items() if k not in ROLE_LISTS}


def save(tenant_id, onboarding, extra, by=None):
    """
    Write what a card saved: systems, evidence and the team's people to their tables,
    the rest to `onboarding` (returned). The table lists leave `onboarding`.
    """
    merged = {k: v for k, v in onboarding.items() if k not in TABLE_KEYS}
    for key, value in extra.items():
        if key == "systems":
            save_systems(tenant_id, value)
        elif key == "evidence":
            save_evidence(tenant_id, value)
        elif key == "team_setup":
            merged["team_setup"] = save_team(tenant_id, value, by)
        else:
            merged[key] = value
    if (
        "systems" not in extra
        and onboarding.get("systems")
        and not AISystem.objects.filter(tenant_id=tenant_id).exists()
    ):
        save_systems(tenant_id, onboarding["systems"])  # first write after the tables arrived
    if (
        "evidence" not in extra
        and onboarding.get("evidence")
        and not AIEvidence.objects.filter(tenant_id=tenant_id).exists()
    ):
        save_evidence(tenant_id, onboarding["evidence"])
    return merged


def workspace_data(tenant_id):
    """Everything saved for an organisation, tables included ({} when unknown)."""
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    return load(tenant_id, workspace.onboarding) if workspace else {}
