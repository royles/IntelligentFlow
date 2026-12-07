"""Names and rules specific to WeaveFlow."""

import re

APP = "WeaveFlow"
PREFIX = "WEAVEFLOW"
LEGACY_PREFIX = "INTELLIGENTFLOW"
TOKEN_PREFIX = "if"

# Shown on the OAuth consent page, after "wants to use ... as you."
CONSENT_NOTE = "It will see the services you can see, and any changes it makes will be recorded under your name."

# Requests that need the admin role, as (methods, path pattern). Everything else
# under /api needs only a signed-in user with the role for the surface used.
# Registering services and changing them holds credentials for other apps, so it is admin only.
_WRITE = {"POST", "PUT", "PATCH", "DELETE"}
ADMIN_ROUTES = [
    ({"PUT", "POST"}, re.compile(r"^/api/models(/test)?$")),
    (_WRITE, re.compile(r"^/api/services(/.*)?$")),
    (_WRITE, re.compile(r"^/api/discover$")),
    (_WRITE, re.compile(r"^/api/links(/.*)?$")),
    (_WRITE, re.compile(r"^/api/blueprints(/.*)?$")),
    (_WRITE, re.compile(r"^/api/recommendations(/.*)?$")),
    (_WRITE, re.compile(r"^/api/reconcile$")),
    ({"GET", *_WRITE}, re.compile(r"^/api/auth/users(/.*)?$")),
]
