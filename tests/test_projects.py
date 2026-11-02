import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient):
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_crud_projects(client: AsyncClient):
    # 1. List existing
    resp = await client.get("/api/v1/projects")
    assert resp.status_code == 200
    res_json = resp.json()
    assert res_json["success"] is True
    assert any(p["id"] == "proj-1" for p in res_json["data"])

    # 2. Create a new project
    payload = {
        "title": "Nouveau Projet Test",
        "description": "Description test",
        "status": "pending",
    }
    create_resp = await client.post("/api/v1/projects", json=payload)
    assert create_resp.status_code == 201
    created_data = create_resp.json()["data"]
    project_id = created_data["id"]
    assert created_data["title"] == payload["title"]

    # 3. Get single project
    get_resp = await client.get(f"/api/v1/projects/{project_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["id"] == project_id

    # 4. Update project
    update_payload = {"title": "Titre Modifié", "status": "active"}
    update_resp = await client.put(f"/api/v1/projects/{project_id}", json=update_payload)
    assert update_resp.status_code == 200
    assert update_resp.json()["data"]["title"] == "Titre Modifié"

    # 5. Delete project
    del_resp = await client.delete(f"/api/v1/projects/{project_id}")
    assert del_resp.status_code == 200

    # 6. Verify deletion
    not_found_resp = await client.get(f"/api/v1/projects/{project_id}")
    assert not_found_resp.status_code == 404
