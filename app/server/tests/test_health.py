from fastapi.testclient import TestClient

from lineapp.main import create_app


def test_health_reports_ok(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert isinstance(body["engine_version"], str) and body["engine_version"]


def test_spa_fallback_serves_index(paths):
    paths.web_dist.mkdir(parents=True)
    (paths.web_dist / "index.html").write_text("<html>SPA</html>")
    with TestClient(create_app(paths)) as c:
        r = c.get("/history")
        assert r.status_code == 200 and "SPA" in r.text
        assert c.get("/api/nope").status_code == 404
        assert c.get("/api/health").status_code == 200
