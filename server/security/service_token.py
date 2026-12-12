"""Who is calling, for the standup bot (a program, not a signed-in person).

`require_standup_service` guards the `/integrations` endpoints. The bot sends the shared secret in the
`X-Service-Token` header (STANDUP_INTEGRATION_TOKEN, at least 32 characters). Answers, in this order:
  503 `integration_not_configured`  no usable token is set here, so the endpoints are off.
  401 `invalid_service_token`       the header is missing or wrong.
The token is compared in constant time and never written to a log or an error message. It lets the bot act for any
assignee, so it is a server-to-server secret: it never goes to a browser.
"""
import hmac

from fastapi import Request

from core.config import settings
from core.exceptions import AppError

SERVICE_HEADER = "X-Service-Token"


def require_standup_service(request: Request) -> None:
    if not settings.standup_integration_enabled:
        raise AppError("integration_not_configured", "The standup integration is not set up on this server.", 503)
    sent = request.headers.get(SERVICE_HEADER, "")
    if not hmac.compare_digest(sent.encode(), settings.standup_integration_token.encode()):
        raise AppError("invalid_service_token", "The service token is missing or wrong.", 401)
