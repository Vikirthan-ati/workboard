from fastapi import APIRouter

from notifications.routers import notifications

router = APIRouter()
router.include_router(notifications.router)
