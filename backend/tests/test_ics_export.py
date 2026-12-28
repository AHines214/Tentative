from tests.helpers import create_event, register_user


def test_ics_file_export_format(client):
    headers = register_user(client)
    event = create_event(client, headers, title="Project Milestone Review", location="Virtual Room A")
    resp = client.get(f"/api/calendar/events/{event['id']}.ics")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "text/calendar; charset=utf-8"
    
    body = resp.text
    assert "BEGIN:VCALENDAR" in body
    assert "VERSION:2.0" in body
    assert "BEGIN:VEVENT" in body
    assert "SUMMARY:Project Milestone Review" in body
    assert "LOCATION:Virtual Room A" in body
    assert "END:VCALENDAR" in body


def test_ics_export_not_found(client):
    resp = client.get("/api/calendar/events/99999.ics")
    assert resp.status_code == 404
