from extension import db
from datetime import datetime

class Batch(db.Model):
    __tablename__ = "batches"

    id          = db.Column(db.Integer, primary_key=True)
    name        = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(255), nullable=True)
    schedule    = db.Column(db.String(100), nullable=True)   # e.g. "Mon-Fri 9am"
    capacity    = db.Column(db.Integer, default=30)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)

    # Students in this batch
    students = db.relationship("StudentProfile", backref="batch", lazy="dynamic")

    def __init__(self, name, description="", schedule="", capacity=30):
        self.name        = name
        self.description = description
        self.schedule    = schedule
        self.capacity    = capacity
