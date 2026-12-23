"""
"Sign in with Microsoft" (Microsoft Entra ID / Teams accounts).

Flow (the frontend opens step 1 in a popup / new tab):
  1. GET /api/v1/auth/microsoft/login/?redirect_uri=<frontend url>
     -> redirects to the Microsoft sign-in page
  2. Microsoft redirects back to GET /api/v1/auth/microsoft/callback/
     -> user is created or found, gaic JWTs are issued and posted to the
        frontend window (window.opener.postMessage), then this tab opens Teams.
  3. Only when the organization has no iso42001ready team yet, or the app is missing
     from it or out of date: the tab continues to
     GET /api/v1/auth/microsoft/teams-setup/, which asks Microsoft for the
     team-setup scopes separately (so login never depends on them), creates
     the team with its channels (apps.teams_bot.setup) and opens ISO42001 Dashboard.
     It first asks for the admin scopes, so an admin's one approval also publishes
     the app to the organization's catalog; anyone else falls back to the basic
     scopes and is shown a link to send their admin (admin consent, step 4).
  4. GET /api/v1/auth/microsoft/callback/?admin_consent=True&state=admin-consent:
     the admin approved every permission, including the Application permission
     that adds each person who signs in to the iso42001ready team (no join requests).

The MSAL auth-code flow (state, nonce, PKCE verifier) is kept in the Django
session between the two requests; both are top-level navigations on the
backend's own domain, so the session cookie is sent on the callback.
"""

import logging
from urllib.parse import urlencode, urlsplit

import msal
from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from rest_framework_simplejwt.tokens import RefreshToken

from apps.teams_bot import setup as teams_setup
from apps.teams_bot.models import TeamsWorkspace

from .models import User
from .serializers import UserSerializer

logger = logging.getLogger(__name__)

SESSION_KEY = "microsoft_auth_flow"
TEAMS_SETUP_KEY = "microsoft_teams_setup"
ADMIN_CONSENT_STATE = "admin-consent"
# openid/profile/offline_access are added by MSAL itself. Keep this to
# low-risk scopes users can approve themselves, so sign-in never needs an
# admin. Teams channels are created by the Teams app (apps.teams_bot), not here.
SCOPES = ["User.Read", "email"]


class MicrosoftLoginError(Exception):
    pass


def _msal_app():
    return msal.ConfidentialClientApplication(
        settings.MICROSOFT_CLIENT_ID,
        authority=f"https://login.microsoftonline.com/{settings.MICROSOFT_TENANT_ID}",
        client_credential=settings.MICROSOFT_CLIENT_SECRET,
    )


def _callback_url(request):
    return settings.MICROSOFT_REDIRECT_URI or request.build_absolute_uri(
        reverse("microsoft-callback")
    )


def _origin(url):
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _is_allowed_redirect(url):
    parts = urlsplit(url or "")
    return parts.scheme in ("http", "https") and _origin(url) in settings.CORS_ALLOWED_ORIGINS


def _keep_opener(response):
    # Django's default COOP "same-origin" makes the browser cut the popup off
    # from the frontend tab that opened it (window.opener becomes null), so the
    # callback page could not postMessage the tokens nor open Teams.
    response["Cross-Origin-Opener-Policy"] = "unsafe-none"
    return response


def teams_url(tenant_id):
    return "https://teams.microsoft.com/?" + urlencode({"tenantId": tenant_id})


def admin_consent_url(request, tenant_id):
    """
    The link a Microsoft 365 admin opens to approve, for everyone, every permission
    on the app registration: the admin scopes and the Application permission that
    adds people to the team (Application permissions can only be granted this way).
    """
    query = urlencode(
        {
            "client_id": settings.MICROSOFT_CLIENT_ID,
            "scope": "https://graph.microsoft.com/.default",
            "redirect_uri": _callback_url(request),
            "state": ADMIN_CONSENT_STATE,
        }
    )
    return f"https://login.microsoftonline.com/{tenant_id}/v2.0/adminconsent?{query}"


def get_or_create_microsoft_user(claims):
    """Find the user for these id_token claims, creating one on first sign-in."""
    oid, tid = claims.get("oid"), claims.get("tid")
    if not oid or not tid:
        raise MicrosoftLoginError("Microsoft did not return an account id.")

    user = User.objects.filter(ms_oid=oid, ms_tenant_id=tid).first()
    if user:
        return user, False

    email = (claims.get("email") or claims.get("preferred_username") or "").strip().lower()
    if not email or "@" not in email:
        raise MicrosoftLoginError("Your Microsoft account has no email address.")

    # Never attach a Microsoft identity to an existing account just because the
    # email matches: in multi-tenant setups the email claim is not verified.
    if (
        User.objects.filter(email__iexact=email).exists()
        or User.objects.filter(username__iexact=email).exists()
    ):
        raise MicrosoftLoginError(
            "An account with this email already exists. Please sign in with your password."
        )

    user = User(
        username=email,
        email=email,
        first_name=claims.get("given_name", ""),
        last_name=claims.get("family_name", ""),
        login_provider=User.LoginProvider.MICROSOFT,
        ms_oid=oid,
        ms_tenant_id=tid,
    )
    if not user.first_name and claims.get("name"):
        user.first_name, _, user.last_name = claims["name"].partition(" ")
    user.set_unusable_password()
    user.save()
    return user, True


@require_GET
def microsoft_login(request):
    if not settings.MICROSOFT_CLIENT_ID:
        return JsonResponse({"error": "Microsoft login is not configured."}, status=503)

    redirect_uri = request.GET.get("redirect_uri", "")
    if not _is_allowed_redirect(redirect_uri):
        return JsonResponse({"error": "Missing or not allowed redirect_uri."}, status=400)

    flow = _msal_app().initiate_auth_code_flow(
        SCOPES, redirect_uri=_callback_url(request), prompt="select_account"
    )
    request.session[SESSION_KEY] = {"flow": flow, "frontend": redirect_uri}
    return _keep_opener(HttpResponseRedirect(flow["auth_uri"]))


@require_GET
def microsoft_teams_setup(request):
    """
    Second step after login, opened by the login popup when the organization
    has no iso42001ready team yet: ask Microsoft for the team-setup scopes, then
    microsoft_callback creates the team and opens it.
    """
    pending = request.session.get(TEAMS_SETUP_KEY)
    if not pending or not settings.MICROSOFT_CLIENT_ID:
        return HttpResponseRedirect("https://teams.microsoft.com/")

    # Ask for the admin scopes unless this person already could not approve them.
    workspace = TeamsWorkspace.objects.filter(tenant_id=pending["tenant"]).first()
    admin = not pending.get("basic") and not (workspace and workspace.update_tried(pending["oid"]))
    flow = _msal_app().initiate_auth_code_flow(
        teams_setup.ADMIN_SCOPES if admin else teams_setup.SCOPES,
        redirect_uri=_callback_url(request),
        login_hint=pending["login_hint"],
    )
    request.session[SESSION_KEY] = {
        "flow": flow,
        "frontend": "",
        "purpose": "teams_setup",
        "admin": admin,
    }
    return _keep_opener(HttpResponseRedirect(flow["auth_uri"]))


def _mark_update_tried(tenant_id, oid):
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first()
    if workspace:
        workspace.mark_update_tried(oid)


def _teams_setup_callback(request, stored):
    pending = request.session.pop(TEAMS_SETUP_KEY, None) or {}
    fallback = teams_url(pending["tenant"]) if pending else "https://teams.microsoft.com/"

    def failed(message):
        context = {"message": message, "teams_url": fallback}
        return _keep_opener(render(request, "teams_bot/setup_failed.html", context, status=400))

    if not pending:
        return failed("Teams setup session expired. Please sign in again.")

    result = _msal_app().acquire_token_by_auth_code_flow(stored["flow"], request.GET.dict())
    if "error" in result:
        logger.warning(
            "Teams setup consent failed: %s %s",
            result.get("error"),
            result.get("error_description", "")[:200],
        )
        if stored.get("admin"):
            # Not an admin (or the admin said no): set up the team with the basic scopes.
            _mark_update_tried(pending["tenant"], pending["oid"])
            request.session[TEAMS_SETUP_KEY] = {**pending, "basic": True}
            return _keep_opener(HttpResponseRedirect(reverse("microsoft-teams-setup")))
        return failed(
            "iso42001ready could not set up its team in Microsoft Teams. If your organization "
            "requires it, ask your Microsoft 365 admin to approve iso42001ready, then sign in "
            "again."
        )

    claims = result.get("id_token_claims") or {}
    if (claims.get("oid"), claims.get("tid")) != (pending["oid"], pending["tenant"]):
        return failed(
            "Please finish Teams setup with the same Microsoft account you signed in with."
        )

    user = User.objects.filter(pk=pending["user"]).first()
    team = teams_setup.ensure_gaic_team(
        result.get("access_token", ""), user, pending["tenant"], publish=bool(stored.get("admin"))
    )
    if team["status"] == "failed":
        return failed(
            "iso42001ready could not create its team in Microsoft Teams. Please try again later."
        )
    workspace = TeamsWorkspace.objects.filter(tenant_id=pending["tenant"]).first()
    link = (workspace and workspace.teams_link()) or team["web_url"] or fallback
    joined = workspace and workspace.team_id and teams_setup.join_team(workspace, pending["oid"])
    if stored.get("admin"):
        if joined == "no_permission":
            # One more approval, so everyone else is added to the team on sign-in.
            return _keep_opener(HttpResponseRedirect(admin_consent_url(request, pending["tenant"])))
        return _keep_opener(HttpResponseRedirect(link))  # the app is published in the background
    if workspace and workspace.app_outdated():
        # This sign-in could not bring the app up to date; don't ask this person again.
        workspace.mark_update_tried(pending["oid"])
        if not workspace.bot_installed and not workspace.app_version:
            context = {
                "teams_url": link,
                "consent_url": admin_consent_url(request, pending["tenant"]),
            }
            return _keep_opener(render(request, "teams_bot/setup_needs_admin.html", context))
    return _keep_opener(HttpResponseRedirect(link))


def _admin_consent_callback(request):
    """Microsoft's answer to admin_consent_url: everyone gets to try the update again."""
    tenant_id = request.GET.get("tenant", "")
    approved = request.GET.get("admin_consent", "").lower() == "true"
    workspace = TeamsWorkspace.objects.filter(tenant_id=tenant_id).first() if tenant_id else None
    if approved and workspace:
        workspace.app_update = {}
        workspace.save(update_fields=["app_update", "updated_at"])
    elif not approved:
        logger.warning(
            "Admin consent not given: %s %s",
            request.GET.get("error", ""),
            request.GET.get("error_description", "")[:200],
        )
    teams_link = workspace.teams_link() if workspace and workspace.team_id else ""
    context = {
        "approved": approved,
        "frontend_url": settings.FRONTEND_URL,
        "teams_url": teams_link,
    }
    return render(request, "teams_bot/admin_consent.html", context, status=200 if approved else 400)


@require_GET
def microsoft_callback(request):
    if request.GET.get("state") == ADMIN_CONSENT_STATE:
        return _admin_consent_callback(request)
    stored = request.session.pop(SESSION_KEY, None)
    if stored and stored.get("purpose") == "teams_setup":
        return _teams_setup_callback(request, stored)

    frontend = stored["frontend"] if stored else ""
    context = {"frontend_url": frontend, "frontend_origin": _origin(frontend) if frontend else ""}

    try:
        if not stored:
            raise MicrosoftLoginError("Login session expired. Please try again.")

        result = _msal_app().acquire_token_by_auth_code_flow(stored["flow"], request.GET.dict())
        if "error" in result:
            logger.warning(
                "Microsoft login failed: %s %s",
                result.get("error"),
                result.get("error_description", "")[:200],
            )
            if result.get("error") == "access_denied":
                raise MicrosoftLoginError("Microsoft sign-in was cancelled.")
            raise MicrosoftLoginError("Microsoft sign-in failed. Please try again.")

        claims = result["id_token_claims"]
        user, is_new_user = get_or_create_microsoft_user(claims)
        if not user.is_active:
            raise MicrosoftLoginError("This account is disabled.")
    except MicrosoftLoginError as exc:
        context["payload"] = {"type": "MICROSOFT_LOGIN", "success": False, "error": str(exc)}
        return _keep_opener(render(request, "users/microsoft_callback.html", context, status=400))

    # The organization's iso42001ready team (apps.teams_bot). If it isn't set up yet,
    # the iso42001ready app isn't in it, or the app is out of date (and this person
    # hasn't already tried to update it), the popup continues to the Teams setup
    # step, which creates the team, adds the app and/or publishes the new version.
    workspace = TeamsWorkspace.objects.filter(tenant_id=claims["tid"]).first()
    ready = workspace is not None and workspace.status == TeamsWorkspace.Status.READY
    open_in_teams = (ready and workspace.teams_link()) or teams_url(claims["tid"])
    if ready and workspace.team_id:
        # Into the team before Teams opens, so nobody has to approve a join request.
        teams_setup.join_team(workspace, claims["oid"])
    current = ready and (not workspace.app_outdated() or workspace.update_tried(claims["oid"]))
    if ready and workspace.bot_installed and current:
        context["teams_url"] = open_in_teams
    else:
        request.session[TEAMS_SETUP_KEY] = {
            "user": str(user.pk),
            "oid": claims["oid"],
            "tenant": claims["tid"],
            "login_hint": user.email,
        }
        context["teams_url"] = request.build_absolute_uri(reverse("microsoft-teams-setup"))

    refresh = RefreshToken.for_user(user)
    context["payload"] = {
        "type": "MICROSOFT_LOGIN",
        "success": True,
        "tokens": {"access": str(refresh.access_token), "refresh": str(refresh)},
        "user": UserSerializer(user).data,
        "is_new_user": is_new_user,
        "teams_url": open_in_teams,
        "teams_team": {
            "status": workspace.status if workspace else "not_installed",
            "team_id": workspace.team_id if workspace else "",
            "team_name": workspace.team_name if workspace else "",
        },
    }
    logger.info("Microsoft login: user=%s new=%s", user.pk, is_new_user)
    return _keep_opener(render(request, "users/microsoft_callback.html", context))
