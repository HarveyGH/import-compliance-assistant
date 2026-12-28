"""
api/config.py
-------------------------------------------------------------------
Settings for the web back end. Each one comes from an environment variable
or the project's .env file (see settings.py); the defaults are for local
development only.
"""

import settings

# The same MySQL settings agent.py and mcp_server.py use.
MYSQL_CONFIG = settings.MYSQL_CONFIG

# Signs the web login tokens. Anyone who knows it can forge a token,
# so it must never appear in front-end code. Set WEB_JWT_SECRET to a long
# random string anywhere other than your own computer.
JWT_SECRET = settings.get("WEB_JWT_SECRET", "dev-only-secret-change-me-0f3c9a7e5b1d")

# The developer logs in with this password. Change it with WEB_DEV_PASSWORD.
DEVELOPER_PASSWORD = settings.get("WEB_DEV_PASSWORD", "dev-password")

TOKEN_TTL_HOURS = 8

USING_DEFAULT_SECRETS = not settings.get("WEB_JWT_SECRET") or not settings.get("WEB_DEV_PASSWORD")
