"""Renaming a team: an admin or the team's own manager; every rename is audited."""
import pytest

from sqlalchemy import select

from models import AccessAuditLog
from tests.conftest import make_team


def rename(directory, who, team, name, reason="new name"):
    return directory.call(who, "PATCH", f"/teams/{team['id']}/name", json={"name": name, "reason": reason})


def test_an_admin_renames_a_team_and_it_is_audited(directory, admin, db):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))

    assert rename(directory, admin, team, "  New Product  ").json()["name"] == "New Product"  # trimmed

    entry = db.scalars(select(AccessAuditLog).where(AccessAuditLog.action == "team.rename")).one()
    assert (entry.details, entry.reason) == ({"old_name": "NPI", "new_name": "New Product"}, "new name")


def test_a_manager_renames_their_own_team_without_a_reason_but_not_another(directory, admin):
    asha, ravi = directory.person("Asha"), directory.person("Ravi")
    team = make_team(directory, admin, "NPI", asha)
    other = make_team(directory, admin, "Validation", ravi)

    assert rename(directory, asha, team, "Product", reason=None).status_code == 200
    assert rename(directory, asha, other, "Hijacked").status_code == 403
    assert rename(directory, admin, other, "Product2", reason=None).status_code == 422  # an admin must give a reason


def test_a_rename_needs_a_new_unused_name(directory, admin):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))
    make_team(directory, admin, "Validation", directory.person("Ravi"))

    codes = [rename(directory, admin, team, n).json()["detail"]["code"] for n in ("NPI", "  ", "VALIDATION")]
    assert codes == ["same_name", "name_required", "team_name_taken"]
    assert rename(directory, admin, team, "npi").status_code == 200  # a change of case only is allowed


def test_rename_rejects_a_slug_collision(directory, admin):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))
    make_team(directory, admin, "A B", directory.person("Ravi"))

    response = rename(directory, admin, team, "A-B")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "team_name_taken"


@pytest.mark.parametrize("name", ["ManageUsers", "Suggestions"])
def test_rename_rejects_reserved_slugs(directory, admin, name):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))
    response = rename(directory, admin, team, name)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "team_name_reserved"
