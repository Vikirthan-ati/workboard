"""The Slack standup bot's endpoints as one router: pending tasks (read) and moves (write). Every one needs the service
token, so the check is on the router and no endpoint can forget it. `server/main.py` mounts this under `/api`."""
from fastapi import APIRouter, Depends

from integrations.slack_standup.routers import moves, pending
from security.service_token import require_standup_service

router = APIRouter(
    prefix="/integrations/slack-standup", tags=["integrations"], dependencies=[Depends(require_standup_service)],
)
router.include_router(pending.router)
router.include_router(moves.router)
