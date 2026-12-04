import logging
from flask import Blueprint, jsonify, request
from sqlalchemy.orm import joinedload

from app.auth import admin_required
from app.models import ActivityLog, db

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")
logger = logging.getLogger(__name__)

DEFAULT_PAGE = 1
DEFAULT_PER_PAGE = 20
MAX_PER_PAGE = 100


def _serialize_activity_log(entry):
    """Serialize an ActivityLog record without exposing sensitive user fields."""
    username = entry.user.username if entry.user else "System / Unknown"
    return {
        "id": entry.id,
        "user_id": entry.user_id,
        "username": username,
        "action": entry.action,
        "detail": entry.detail,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


@admin_bp.route("/activity-logs", methods=["GET"])
@admin_required
def list_activity_logs():
    """Return paginated audit activity logs for administrators only."""
    raw_page = request.args.get("page", str(DEFAULT_PAGE))
    try:
        page = int(raw_page)
        if page < 1:
            return jsonify({"error": "page must be a positive integer greater than or equal to 1"}), 400
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid page parameter, must be an integer"}), 400

    raw_per_page = request.args.get("per_page", str(DEFAULT_PER_PAGE))
    try:
        per_page = int(raw_per_page)
        if per_page < 1:
            return jsonify({"error": "per_page must be a positive integer greater than or equal to 1"}), 400
        per_page = min(per_page, MAX_PER_PAGE)
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid per_page parameter, must be an integer"}), 400

    action_filter = request.args.get("action", "").strip()

    stmt = (
        db.select(ActivityLog)
        .options(joinedload(ActivityLog.user))
        .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
    )
    if action_filter:
        stmt = stmt.where(ActivityLog.action == action_filter)

    pagination = db.paginate(stmt, page=page, per_page=per_page, error_out=False)

    return jsonify({
        "items": [_serialize_activity_log(entry) for entry in pagination.items],
        "pagination": {
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
        },
    }), 200
