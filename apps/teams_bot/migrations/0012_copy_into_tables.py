"""
Copy each organisation's AI systems, evidence and people from TeamsWorkspace.onboarding
into their own tables (ai_systems, ai_evidence, team_members). The lists are kept on the
workspace under "before_tables", so nothing is lost.
"""

from django.db import migrations

ROLE_LISTS = ("admins", "compliance", "owners", "viewers")


def copy_into_tables(apps, schema_editor):
    workspace_model = apps.get_model("teams_bot", "TeamsWorkspace")
    system_model = apps.get_model("teams_bot", "AISystem")
    evidence_model = apps.get_model("teams_bot", "AIEvidence")
    member_model = apps.get_model("teams_bot", "TeamMember")
    for workspace in workspace_model.objects.all():
        data = dict(workspace.onboarding or {})
        tenant = workspace.tenant_id
        systems = data.get("systems") or []
        evidence = data.get("evidence") or []
        team = dict(data.get("team_setup") or {})
        for item in systems:
            system_model.objects.update_or_create(
                tenant_id=tenant,
                system_id=item.get("id") or "",
                defaults={
                    "name": (item.get("name") or "")[:80],
                    "owner_name": (item.get("owner_name") or "")[:200],
                    "review_status": (item.get("review") or {}).get("status") or "",
                    "data": item,
                },
            )
        for item in evidence:
            evidence_model.objects.update_or_create(
                tenant_id=tenant,
                control=item.get("control") or "",
                system_id=item.get("system") or "",
                defaults={"status": item.get("status") or "", "data": item},
            )
        seen = set()
        for key in ROLE_LISTS:
            for person in team.get(key) or []:
                if person.get("aad") and person["aad"] not in seen:
                    seen.add(person["aad"])
                    member_model.objects.update_or_create(
                        tenant_id=tenant,
                        aad=person["aad"],
                        defaults={"name": person.get("name") or "", "role": key},
                    )
        if not (systems or evidence or seen):
            continue
        data["before_tables"] = {
            "systems": systems,
            "evidence": evidence,
            "team": {key: team.get(key) or [] for key in ROLE_LISTS},
        }
        data.pop("systems", None)
        data.pop("evidence", None)
        data["team_setup"] = {k: v for k, v in team.items() if k not in ROLE_LISTS}
        workspace.onboarding = data
        workspace.save(update_fields=["onboarding"])


class Migration(migrations.Migration):
    dependencies = [("teams_bot", "0011_tables")]

    operations = [migrations.RunPython(copy_into_tables, migrations.RunPython.noop)]
