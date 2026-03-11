from extension import db
from datetime import datetime

class ScanSession(db.Model):
    """Represents an active attendance scanning session in a classroom."""
    __tablename__ = "scan_sessions"

    id            = db.Column(db.Integer, primary_key=True)
    batch_id      = db.Column(db.Integer, db.ForeignKey('batches.id'), nullable=True)
    course        = db.Column(db.String(100), nullable=True)
    date          = db.Column(db.Date, nullable=False)
    started_at    = db.Column(db.DateTime, default=datetime.utcnow)
    ended_at      = db.Column(db.DateTime, nullable=True)
    late_after    = db.Column(db.Integer, default=15)   # minutes after which student is Late
    lat           = db.Column(db.Float, nullable=True)  # classroom latitude
    lng           = db.Column(db.Float, nullable=True)  # classroom longitude
    is_active     = db.Column(db.Boolean, default=True)

    scans = db.relationship("ScanRecord", backref="session", cascade="all, delete-orphan")
    batch = db.relationship("Batch", backref="scan_sessions")

    def __init__(self, batch_id, course, date, late_after=15, lat=None, lng=None):
        self.batch_id   = batch_id
        self.course     = course
        self.date       = date
        self.late_after = late_after
        self.lat        = lat
        self.lng        = lng

class ScanRecord(db.Model):
    """A single barcode scan within a session."""
    __tablename__ = "scan_records"

    id          = db.Column(db.Integer, primary_key=True)
    session_id  = db.Column(db.Integer, db.ForeignKey('scan_sessions.id'), nullable=False)
    student_id  = db.Column(db.Integer, db.ForeignKey('student_profile.id'), nullable=False)
    barcode_id  = db.Column(db.String(20), nullable=False)
    scanned_at  = db.Column(db.DateTime, default=datetime.utcnow)
    status      = db.Column(db.String(20), nullable=False, default='Present')  # Present / Late

    student = db.relationship("StudentProfile", backref="scans")

    def __init__(self, session_id, student_id, barcode_id, status='Present'):
        self.session_id = session_id
        self.student_id = student_id
        self.barcode_id = barcode_id
        self.status     = status
