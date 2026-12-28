import pytest

from tests.helpers import register_user


@pytest.fixture
def host_headers(client):
    return register_user(client)


def test_create_event_requires_at_least_one_candidate_date(client, host_headers):
    response = client.post(
        "/api/events",
        json={"title": "Planning", "candidate_dates": []},
        headers=host_headers,
    )

    assert response.status_code == 422


def test_create_event_rejects_invalid_time_format(client, host_headers):
    response = client.post(
        "/api/events",
        json={"title": "Planning", "candidate_dates": ["2026-12-02"], "daily_start_time": "9am"},
        headers=host_headers,
    )

    assert response.status_code == 422


def test_create_event_rejects_zero_capacity(client, host_headers):
    response = client.post(
        "/api/events",
        json={"title": "Planning", "candidate_dates": ["2026-12-02"], "capacity_limit": 0},
        headers=host_headers,
    )

    assert response.status_code == 422


def test_create_event_rejects_unknown_timezone(client, host_headers):
    response = client.post(
        "/api/events",
        json={"title": "Planning", "candidate_dates": ["2026-12-02"], "timezone": "Mars/Olympus"},
        headers=host_headers,
    )

    assert response.status_code == 400
    assert "Unknown timezone" in response.json()["detail"]
