"""When the real engine cannot serve an Event, the run fails loudly; it never turns into NumPy."""

import pytest

from .conftest import make_settings
from .test_events import create, cypher
from .test_presenter import seed, state
from .test_runs import people, start, wait_for_run


@pytest.fixture
def settings():
    return make_settings(backend="aga")


def test_a_run_on_the_aga_engine_without_credentials_fails_with_the_real_reason_and_writes_nothing(client):
    event = create(client)
    people(client, event)
    seed(client, event)

    start(client, event)
    finished = wait_for_run(client, event)

    assert finished["status"] == "error"
    assert finished["error"] == "i18n:aura_not_configured"
    assert finished["simulated"] is False
    assert state(client, event)["hasResults"] is False
    assert cypher("MATCH (t:Tribe) RETURN count(t) AS n")[0]["n"] == 0
