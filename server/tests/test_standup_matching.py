from types import SimpleNamespace

from models import Person
from standups.services.matching import person_matcher


def test_an_unmatched_slack_id_does_not_fall_back_to_email():
    person = Person(slack_user_id="U_ASHA", email="asha@example.org", name="Asha")
    match = person_matcher([person])

    assert match(SimpleNamespace(slack_user_id="U_OTHER", email="asha@example.org")) is None


def test_email_is_used_when_the_standup_person_has_no_slack_id():
    person = Person(slack_user_id="U_ASHA", email="asha@example.org", name="Asha")
    match = person_matcher([person])

    assert match(SimpleNamespace(slack_user_id=None, email="ASHA@example.org")) is person
