"""
settings.py
-------------------------------------------------------------------
Connection settings and secrets for every part of the project, in one place.

Values come from, in this order:
  1. environment variables;
  2. a file named .env in the project root (KEY=VALUE per line; git-ignored);
  3. the defaults below, which hold no real secret.

Copy .env.example to .env and fill in your own values.
"""
import os

_ROOT = os.path.dirname(os.path.abspath(__file__))


def _read_env_file(path):
    values = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return values


_FILE = _read_env_file(os.path.join(_ROOT, ".env"))


def get(key, default=""):
    """A setting: the environment first, then .env, then the default.

    An empty value (for example "WEB_JWT_SECRET=" copied from .env.example)
    counts as not set, so the default is used instead of an empty string.
    """
    for source in (os.environ, _FILE):
        value = source.get(key, "")
        if value != "":
            return value
    return default


MYSQL_CONFIG = {
    "host":     get("MYSQL_HOST", "localhost"),
    "port":     int(get("MYSQL_PORT", "3306")),
    "user":     get("MYSQL_USER", "root"),
    "password": get("MYSQL_PASSWORD", ""),
    "database": get("MYSQL_DATABASE", "ecommerce_ai_test"),
}

# Shared secret between agent.py and mcp_server.py (sent as X-API-Key).
MCP_API_KEY = get("MCP_API_KEY", "local-dev-key")

# Signs the per-customer tokens the MCP server checks (auth.py).
MCP_JWT_SECRET = get("MCP_JWT_SECRET", "change-this-to-a-random-secret-in-production")

# Outgoing order-notification email (a Mailtrap sandbox works for testing).
SMTP_HOST = get("SMTP_HOST", "sandbox.smtp.mailtrap.io")
SMTP_PORT = int(get("SMTP_PORT", "587"))
SMTP_USER = get("SMTP_USER", "")
SMTP_PASS = get("SMTP_PASS", "")
FROM_ADDR = get("FROM_ADDR", "E-commerce AI <no-reply@ecommerce-ai.local>")
