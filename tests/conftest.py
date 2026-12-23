from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def no_app_permissions():
    """Signing in asks Microsoft which Application permissions we have; never for real here."""
    with patch("apps.teams_bot.bot_api.graph_app_roles", return_value=set()) as roles:
        yield roles
