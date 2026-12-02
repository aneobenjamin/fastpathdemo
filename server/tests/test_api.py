def test_health_reports_a_working_database(client):
    body = client.get("/api/health").json()

    assert body["neo4j"] is True
    assert body["backend"] == "local"
    assert body["agaConfigured"] is False
    assert body["llm"] is False
