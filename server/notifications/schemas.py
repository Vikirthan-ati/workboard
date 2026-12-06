import uuid
from datetime import datetime

from pydantic import BaseModel


class NotificationItem(BaseModel):
    id: uuid.UUID
    kind: str
    task_id: uuid.UUID
    task_number: int
    title: str
    actor_name: str
    summary: str
    team: str
    created_at: datetime


class UnreadCount(BaseModel):
    count: int
