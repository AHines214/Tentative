from tests.helpers import create_event, register_user


def test_event_creator_can_delete_event(client):
    headers = register_user(client)
    event = create_event(client, headers)

    response = client.delete(f"/api/events/{event['id']}", headers=headers)

    assert response.status_code == 200
    assert response.json()["message"] == "Event permanently deleted."
    assert client.get(f"/api/events/{event['id']}").status_code == 404


def test_non_owner_cannot_delete_event(client):
    owner_headers = register_user(client, phone="+19725550142", name="Owner")
    other_headers = register_user(client, phone="+19725550143", name="Other user")
    event = create_event(client, owner_headers)

    response = client.delete(f"/api/events/{event['id']}", headers=other_headers)

    assert response.status_code == 403
