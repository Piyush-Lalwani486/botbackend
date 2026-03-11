"""
attendence.py — Attendance + Multi-Session Barcode Scanning

Key design:
  • Multiple sessions can be ACTIVE simultaneously (one per batch)
  • Sessions are identified by batch_id + course + date
  • Starting a session for the same batch+course replaces the old one
  • Different batches run completely independently
"""
from flask import Blueprint, request, jsonify
from extension import db
from datetime import datetime
from modules.attendence  import Attend
from modules.teacher_attend import TeacherAttend
from modules.student     import StudentProfile
from modules.teacher     import TeacherDetail
from modules.activity_log import ActivityLog
from modules.scan_session import ScanSession, ScanRecord
from modules.batch        import Batch

attend_bp = Blueprint('attend_bp', __name__)


# ══════════════════════════════════════════════════════════════════
#  MANUAL ATTENDANCE
# ══════════════════════════════════════════════════════════════════

@attend_bp.route("/save", methods=["POST"])
def api_save_attendance():
    try:
        data = request.get_json() or {}
        raw_date = data.get("date")
        course   = data.get("course", "all")
        records  = data.get("records", [])
        if not raw_date or not records:
            return jsonify({"error": "Date and records are required"}), 400

        selected_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
        saved = 0
        for rec in records:
            sid    = rec.get("student_id")
            status = rec.get("status")
            if not sid or not status:
                continue
            existing = Attend.query.filter_by(student_id=sid, date=selected_date).first()
            if existing:
                existing.status = status
                if course != "all": existing.course = course
            else:
                db.session.add(Attend(
                    student_id=sid, date=selected_date, status=status,
                    course=course if course != "all" else None
                ))
            saved += 1

        db.session.commit()
        return jsonify({"message": f"Saved {saved} records", "count": saved}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/records", methods=["GET"])
def api_get_records():
    try:
        query = Attend.query.order_by(Attend.date.desc())
        if d := request.args.get("date"):
            query = query.filter(Attend.date == datetime.strptime(d, "%Y-%m-%d").date())
        if c := request.args.get("course"):
            if c != "all": query = query.filter(Attend.course == c)

        result = []
        batch_param = request.args.get("batch_id")
        for r in query.all():
            student = StudentProfile.query.get(r.student_id)
            if batch_param and str(getattr(student, 'batch_id', '')) != batch_param:
                continue
            result.append({
                "id":           r.id,
                "student_id":   r.student_id,
                "student_name": f"{student.first_name} {student.last_name}" if student else "Unknown",
                "roll_number":  student.roll_number if student else "",
                "batch":        student.batch.name if student and student.batch else "N/A",
                "course":       r.course or "N/A",
                "date":         r.date.isoformat(),
                "status":       r.status,
            })
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/records/<int:id>", methods=["PUT"])
def api_update_record(id):
    try:
        rec = Attend.query.get(id)
        if not rec: return jsonify({"error": "Record not found"}), 404
        data = request.get_json() or {}
        rec.status = data.get("status", rec.status)
        if data.get("date"):
            rec.date = datetime.strptime(data["date"], "%Y-%m-%d").date()
        db.session.commit()
        return jsonify({"message": "Record updated"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/records/<int:id>", methods=["DELETE"])
def api_delete_record(id):
    try:
        rec = Attend.query.get(id)
        if not rec: return jsonify({"error": "Record not found"}), 404
        db.session.delete(rec)
        db.session.commit()
        return jsonify({"message": "Record deleted"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/reports", methods=["GET"])
def api_get_reports():
    try:
        df = request.args.get("date_from")
        dt = request.args.get("date_to")
        status_p = request.args.get("status", "all")
        utype    = request.args.get("user_type", "all")
        result   = []

        if utype in ("all", "student"):
            q = Attend.query
            if df: q = q.filter(Attend.date >= datetime.strptime(df, "%Y-%m-%d").date())
            if dt: q = q.filter(Attend.date <= datetime.strptime(dt, "%Y-%m-%d").date())
            if status_p != "all": q = q.filter(Attend.status.ilike(status_p))
            for r in q.order_by(Attend.date.desc()).all():
                s = StudentProfile.query.get(r.student_id)
                result.append({
                    "date": r.date.isoformat(),
                    "name": f"{s.first_name} {s.last_name}" if s else "Unknown",
                    "roll": s.roll_number if s else "",
                    "type": "Student", "class": r.course or "N/A",
                    "status": r.status.lower(),
                })

        if utype in ("all", "teacher"):
            q = TeacherAttend.query
            if df: q = q.filter(TeacherAttend.date >= datetime.strptime(df, "%Y-%m-%d").date())
            if dt: q = q.filter(TeacherAttend.date <= datetime.strptime(dt, "%Y-%m-%d").date())
            if status_p != "all": q = q.filter(TeacherAttend.status.ilike(status_p))
            for r in q.order_by(TeacherAttend.date.desc()).all():
                t = TeacherDetail.query.get(r.teacher_id)
                result.append({
                    "date": r.date.isoformat(),
                    "name": t.name if t else "Unknown",
                    "roll": "",
                    "type": "Teacher", "class": t.subject if t else "N/A",
                    "status": r.status.lower(),
                })

        result.sort(key=lambda x: x["date"], reverse=True)
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ══════════════════════════════════════════════════════════════════
#  MULTI-SESSION BARCODE SCANNING
# ══════════════════════════════════════════════════════════════════

@attend_bp.route("/session/start", methods=["POST"])
def api_start_session():
    """
    Start a barcode session for a batch.
    Multiple batches can have active sessions simultaneously.
    Starting a new session for the same batch+course closes the previous one.
    """
    try:
        data       = request.get_json() or {}
        batch_id   = int(data["batch_id"]) if data.get("batch_id") else None
        course     = data.get("course", "").strip()
        late_after = int(data.get("late_after", 15))
        today      = datetime.utcnow().date()

        # Only close existing session if SAME batch+course (not all sessions)
        if batch_id:
            existing = ScanSession.query.filter_by(
                batch_id=batch_id, course=course, date=today, is_active=True
            ).first()
            if existing:
                existing.is_active = False
                existing.ended_at  = datetime.utcnow()

        session = ScanSession(
            batch_id=batch_id, course=course,
            date=today, late_after=late_after,
        )
        db.session.add(session)
        db.session.commit()

        batch_name = session.batch.name if session.batch else "All Students"
        return jsonify({
            "message":    "Session started",
            "session_id": session.id,
            "batch":      batch_name,
            "course":     course or "General",
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/session/<int:session_id>/scan", methods=["POST"])
def api_scan_barcode(session_id):
    """HTTP fallback scan endpoint (WebSocket is primary)."""
    try:
        sess = ScanSession.query.get(session_id)
        if not sess or not sess.is_active:
            return jsonify({"error": "Session not found or ended"}), 404

        barcode_id = (request.get_json() or {}).get("barcode_id", "").strip().upper()
        if not barcode_id:
            return jsonify({"error": "Barcode required"}), 400

        student = StudentProfile.query.filter_by(barcode_id=barcode_id).first()
        if not student:
            return jsonify({"error": "Student not found", "ok": False}), 404

        if ScanRecord.query.filter_by(session_id=session_id, student_id=student.id).first():
            return jsonify({"error": f"{student.first_name} already scanned", "duplicate": True, "ok": False}), 409

        mins    = (datetime.utcnow() - sess.started_at).total_seconds() / 60
        status  = "Late" if mins > sess.late_after else "Present"

        db.session.add(ScanRecord(
            session_id=session_id, student_id=student.id,
            barcode_id=barcode_id, status=status
        ))

        existing = Attend.query.filter_by(student_id=student.id, date=sess.date).first()
        if existing: existing.status = status
        else: db.session.add(Attend(student_id=student.id, date=sess.date, status=status, course=sess.course or None))

        db.session.commit()
        return jsonify({
            "ok": True, "status": status,
            "student_name": f"{student.first_name} {student.last_name}",
            "roll_number":  student.roll_number or "",
            "batch":        student.batch.name if student.batch else "",
            "scanned_at":   datetime.utcnow().strftime("%H:%M:%S"),
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/session/<int:session_id>/end", methods=["POST"])
def api_end_session(session_id):
    """End a session and mark all unscanned batch members absent."""
    try:
        sess = ScanSession.query.get(session_id)
        if not sess: return jsonify({"error": "Session not found"}), 404

        sess.is_active = False
        sess.ended_at  = datetime.utcnow()

        scanned_ids = {sr.student_id for sr in sess.scans}

        if sess.batch_id:
            batch = Batch.query.get(sess.batch_id)
            all_students = list(batch.students) if batch else []
        else:
            all_students = StudentProfile.query.all()

        absent = 0
        for s in all_students:
            if s.id not in scanned_ids:
                ex = Attend.query.filter_by(student_id=s.id, date=sess.date).first()
                if ex: ex.status = "Absent"
                else: db.session.add(Attend(student_id=s.id, date=sess.date, status="Absent", course=sess.course or None))
                absent += 1

        db.session.commit()
        return jsonify({
            "message": "Session ended",
            "scanned": len(scanned_ids),
            "absent":  absent,
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/session/<int:session_id>", methods=["GET"])
def api_get_session(session_id):
    try:
        s = ScanSession.query.get(session_id)
        if not s: return jsonify({"error": "Session not found"}), 404
        scans = []
        for sr in sorted(s.scans, key=lambda x: x.scanned_at, reverse=True):
            st = StudentProfile.query.get(sr.student_id)
            scans.append({
                "student_name": f"{st.first_name} {st.last_name}" if st else "Unknown",
                "roll_number":  st.roll_number if st else "",
                "barcode_id":   sr.barcode_id,
                "status":       sr.status,
                "scanned_at":   sr.scanned_at.strftime("%H:%M:%S"),
            })
        return jsonify({
            "session_id": s.id,
            "batch_id":   s.batch_id,
            "batch":      s.batch.name if s.batch else "All Students",
            "course":     s.course or "",
            "date":       s.date.isoformat(),
            "started_at": s.started_at.strftime("%H:%M"),
            "is_active":  s.is_active,
            "late_after": s.late_after,
            "scan_count": len(s.scans),
            "present":    sum(1 for sr in s.scans if sr.status == "Present"),
            "late":       sum(1 for sr in s.scans if sr.status == "Late"),
            "scans":      scans,
        }), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@attend_bp.route("/sessions/active", methods=["GET"])
def api_active_sessions():
    """Returns all currently active sessions (all batches)."""
    try:
        sessions = ScanSession.query.filter_by(is_active=True).order_by(ScanSession.started_at).all()
        return jsonify([{
            "session_id": s.id,
            "batch_id":   s.batch_id,
            "batch":      s.batch.name if s.batch else "All Students",
            "course":     s.course or "",
            "date":       s.date.isoformat(),
            "started_at": s.started_at.strftime("%H:%M"),
            "late_after": s.late_after,
            "scan_count": len(s.scans),
            "present":    sum(1 for sr in s.scans if sr.status == "Present"),
            "late":       sum(1 for sr in s.scans if sr.status == "Late"),
        } for s in sessions]), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500
