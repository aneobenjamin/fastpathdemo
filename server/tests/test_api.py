def test_health_reports_a_working_database(client):
    body = client.get("/api/health").json()

    assert body["neo4j"] is True
    assert body["backend"] == "local"
    assert body["agaConfigured"] is False
    assert body["llm"] is False


def test_seeded_echoes_show_up_in_the_lobby(client):
    seeded = client.post("/api/seed", json={"perArchetype": 1}).json()
    lobby = client.get("/api/lobby").json()

    assert seeded["bots"] > 0
    assert lobby["bots"] == seeded["bots"]
    assert lobby["count"] == 0
