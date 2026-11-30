"""Permissions are granted to Discord roles in the web UI. The owner (OWNER_DISCORD_ID) has all."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .models import RolePermission

PERMISSIONS = {
    "approve_bounties": "Approve / reject bounties, override amounts",
    "mark_paid": "Mark monthly payouts as paid",
    "verify_ships": "Verify ships and their IDs",
    "manage_events": "Create and edit events",
    "manage_tables": "Edit payout tables and damage brackets",
    "manage_roles": "Edit role permissions and settings",
}


def perms_for(s: Session, user_id: str, role_ids: list[str]) -> set[str]:
    if config.OWNER_DISCORD_ID and user_id == config.OWNER_DISCORD_ID:
        return set(PERMISSIONS)
    if not role_ids:
        return set()
    rows = s.scalars(select(RolePermission.permission).where(RolePermission.role_id.in_(role_ids))).all()
    return set(rows) & set(PERMISSIONS)
