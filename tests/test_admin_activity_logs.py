from datetime import datetime, timedelta, timezone
import uuid

import pytest

from app.models import ActivityLog, User, db


def _cleanup_created_rows(log_ids, user_ids):
    if log_ids:
        ActivityLog.query.filter(ActivityLog.id.in_(log_ids)).delete(synchronize_session=False)
    if user_ids:
        ActivityLog.query.filter(ActivityLog.user_id.in_(user_ids)).delete(synchronize_session=False)
        User.query.filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.session.commit()


def test_unauthenticated_request_returns_401(client):
    """Unauthenticated request to /admin/activity-logs returns 401."""
    res = client.get("/admin/activity-logs")
    assert res.status_code == 401
    assert "error" in res.get_json()


def test_regular_user_receives_403(client, regular_user_headers):
    """Authenticated non-admin user receives 403 Forbidden."""
    res = client.get("/admin/activity-logs", headers=regular_user_headers)
    assert res.status_code == 403
    assert "administrator" in res.get_json()["error"].lower()


def test_admin_receives_200_and_expected_schema(client, app, auth_headers):
    """Authenticated administrator receives 200 with items, pagination, and no sensitive fields."""
    with app.app_context():
        res = client.get("/admin/activity-logs", headers=auth_headers)
        assert res.status_code == 200
        data = res.get_json()
        assert "items" in data
        assert "pagination" in data
        assert data["pagination"]["page"] == 1
        assert data["pagination"]["per_page"] == 20
        assert data["pagination"]["total"] >= 1
        assert data["pagination"]["pages"] >= 1

        first = data["items"][0]
        assert set(first.keys()) == {
            "id",
            "user_id",
            "username",
            "action",
            "detail",
            "created_at",
        }
        serialized = str(data).lower()
        assert "password_hash" not in serialized
        assert "secret_key" not in serialized


def test_logs_returned_newest_first_with_id_tiebreaker(client, app, auth_headers):
    """Logs are ordered by created_at DESC, then id DESC."""
    created_log_ids = []
    suffix = uuid.uuid4().hex[:6]
    action_tag = f"order_test_{suffix}"
    base_time = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None)

    with app.app_context():
        admin = User.query.filter_by(username="testadmin").first()
        try:
            older = ActivityLog(
                user_id=admin.id,
                action=action_tag,
                detail="oldest event",
                created_at=base_time,
            )
            tie_first = ActivityLog(
                user_id=admin.id,
                action=action_tag,
                detail="tie earlier id",
                created_at=base_time + timedelta(minutes=5),
            )
            tie_second = ActivityLog(
                user_id=admin.id,
                action=action_tag,
                detail="tie later id",
                created_at=base_time + timedelta(minutes=5),
            )
            newest = ActivityLog(
                user_id=admin.id,
                action=action_tag,
                detail="newest event",
                created_at=base_time + timedelta(minutes=10),
            )
            db.session.add_all([older, tie_first, tie_second, newest])
            db.session.commit()
            created_log_ids = [older.id, tie_first.id, tie_second.id, newest.id]

            res = client.get(f"/admin/activity-logs?action={action_tag}", headers=auth_headers)
            assert res.status_code == 200
            items = res.get_json()["items"]
            assert [item["detail"] for item in items] == [
                "newest event",
                "tie later id",
                "tie earlier id",
                "oldest event",
            ]
        finally:
            _cleanup_created_rows(created_log_ids, [])


def test_pagination_works_correctly(client, app, auth_headers):
    """Pagination returns non-overlapping pages and accurate totals."""
    created_log_ids = []
    suffix = uuid.uuid4().hex[:6]
    action_tag = f"page_test_{suffix}"
    base_time = datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None)

    with app.app_context():
        admin = User.query.filter_by(username="testadmin").first()
        try:
            logs = [
                ActivityLog(
                    user_id=admin.id,
                    action=action_tag,
                    detail=f"event-{i}",
                    created_at=base_time + timedelta(seconds=i),
                )
                for i in range(7)
            ]
            db.session.add_all(logs)
            db.session.commit()
            created_log_ids = [entry.id for entry in logs]

            res_p1 = client.get(
                f"/admin/activity-logs?action={action_tag}&page=1&per_page=3",
                headers=auth_headers,
            )
            assert res_p1.status_code == 200
            data_p1 = res_p1.get_json()
            assert len(data_p1["items"]) == 3
            assert data_p1["pagination"] == {
                "page": 1,
                "per_page": 3,
                "total": 7,
                "pages": 3,
            }
            assert [i["detail"] for i in data_p1["items"]] == ["event-6", "event-5", "event-4"]

            res_p2 = client.get(
                f"/admin/activity-logs?action={action_tag}&page=2&per_page=3",
                headers=auth_headers,
            )
            assert res_p2.status_code == 200
            data_p2 = res_p2.get_json()
            assert [i["detail"] for i in data_p2["items"]] == ["event-3", "event-2", "event-1"]

            res_p3 = client.get(
                f"/admin/activity-logs?action={action_tag}&page=3&per_page=3",
                headers=auth_headers,
            )
            assert res_p3.status_code == 200
            data_p3 = res_p3.get_json()
            assert [i["detail"] for i in data_p3["items"]] == ["event-0"]
        finally:
            _cleanup_created_rows(created_log_ids, [])


def test_per_page_is_capped_at_100(client, app, auth_headers):
    """Requested per_page > 100 is capped at 100 items per page."""
    created_log_ids = []
    suffix = uuid.uuid4().hex[:6]
    action_tag = f"cap_test_{suffix}"

    with app.app_context():
        admin = User.query.filter_by(username="testadmin").first()
        try:
            logs = [
                ActivityLog(
                    user_id=admin.id,
                    action=action_tag,
                    detail=f"cap-event-{i}",
                )
                for i in range(105)
            ]
            db.session.add_all(logs)
            db.session.commit()
            created_log_ids = [entry.id for entry in logs]

            res = client.get(
                f"/admin/activity-logs?action={action_tag}&per_page=250",
                headers=auth_headers,
            )
            assert res.status_code == 200
            data = res.get_json()
            assert data["pagination"]["per_page"] == 100
            assert data["pagination"]["total"] == 105
            assert data["pagination"]["pages"] == 2
            assert len(data["items"]) == 100
        finally:
            _cleanup_created_rows(created_log_ids, [])


def test_action_filtering_works(client, app, auth_headers):
    """Action query parameter filters strictly by matching action."""
    created_log_ids = []
    suffix = uuid.uuid4().hex[:6]
    action_a = f"filter_a_{suffix}"
    action_b = f"filter_b_{suffix}"

    with app.app_context():
        admin = User.query.filter_by(username="testadmin").first()
        try:
            log_a = ActivityLog(user_id=admin.id, action=action_a, detail="alpha")
            log_b = ActivityLog(user_id=admin.id, action=action_b, detail="beta")
            db.session.add_all([log_a, log_b])
            db.session.commit()
            created_log_ids = [log_a.id, log_b.id]

            res = client.get(f"/admin/activity-logs?action={action_a}", headers=auth_headers)
            assert res.status_code == 200
            items = res.get_json()["items"]
            assert len(items) == 1
            assert items[0]["action"] == action_a
            assert items[0]["detail"] == "alpha"
        finally:
            _cleanup_created_rows(created_log_ids, [])


def test_null_user_id_handled_safely(client, app, auth_headers):
    """Logs with user_id=NULL return safely with fallback username label."""
    created_log_ids = []
    suffix = uuid.uuid4().hex[:6]
    action_tag = f"null_user_{suffix}"

    with app.app_context():
        try:
            anon_log = ActivityLog(
                user_id=None,
                action=action_tag,
                detail="Failed login for unknown account",
            )
            db.session.add(anon_log)
            db.session.commit()
            created_log_ids = [anon_log.id]

            res = client.get(f"/admin/activity-logs?action={action_tag}", headers=auth_headers)
            assert res.status_code == 200
            items = res.get_json()["items"]
            assert len(items) == 1
            assert items[0]["user_id"] is None
            assert items[0]["username"] == "System / Unknown"
            assert items[0]["detail"] == "Failed login for unknown account"
        finally:
            _cleanup_created_rows(created_log_ids, [])


def test_empty_result_set_returns_valid_empty_response(client, app, auth_headers):
    """Unmatched filter or empty result set returns valid 200 JSON structure with empty items."""
    res = client.get(
        "/admin/activity-logs?action=non_existent_action_xyz_999",
        headers=auth_headers,
    )
    assert res.status_code == 200
    assert res.get_json() == {
        "items": [],
        "pagination": {
            "page": 1,
            "per_page": 20,
            "total": 0,
            "pages": 0,
        },
    }


@pytest.mark.parametrize(
    "query_string",
    [
        "page=0",
        "page=-1",
        "page=abc",
        "per_page=0",
        "per_page=-5",
        "per_page=xyz",
    ],
)
def test_invalid_pagination_parameters_return_400(client, auth_headers, query_string):
    """Invalid page or per_page parameters return 400 with error message."""
    res = client.get(f"/admin/activity-logs?{query_string}", headers=auth_headers)
    assert res.status_code == 400
    assert "error" in res.get_json()


def test_frontend_includes_admin_activity_logs_ui(client):
    """Frontend UI serves Activity Logs navigation, table, and safe textContent rendering."""
    res = client.get("/ui")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert "activityLogsView" in html
    assert "navActivityLogsBtn" in html
    assert "/admin/activity-logs" in html
    assert "loadActivityLogs" in html
