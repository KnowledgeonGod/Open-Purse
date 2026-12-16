from collections.abc import Callable
from typing import Any

from django.http import HttpRequest, HttpResponse


InviteCompletionHandler = Callable[[HttpRequest, Any], HttpResponse | None]
_invite_completion_handler: InviteCompletionHandler | None = None


def register_invite_completion_handler(handler: InviteCompletionHandler) -> None:
    """Register invite completion without making accounts depend on funds."""
    global _invite_completion_handler
    _invite_completion_handler = handler


def complete_pending_invite(request: HttpRequest, user: Any) -> HttpResponse | None:
    """Complete an invite flow through the handler registered by funds."""
    if _invite_completion_handler is None:
        return None
    return _invite_completion_handler(request, user)
