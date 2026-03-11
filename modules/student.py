from extension import db
from datetime import datetime
import random, string

enrollments = db.Table(
    'enrollments',
    db.Column('student_id', db.Integer, db.ForeignKey('student_profile.id'), primary_key=True),
    db.Column('course_id',  db.Integer, db.ForeignKey('courses.id'),         primary_key=True),
    db.Column('enrolled_date', db.DateTime, default=datetime.utcnow)
)

def generate_barcode():
    return 'FF' + ''.join(random.choices(string.digits, k=6))

class StudentProfile(db.Model):
    __tablename__ = "student_profile"

    id           = db.Column(db.Integer, primary_key=True)
    first_name   = db.Column(db.String(50),  nullable=False)
    last_name    = db.Column(db.String(50),  nullable=False)
    age          = db.Column(db.Integer,     nullable=False)
    joining_date = db.Column(db.Date)
    barcode_id   = db.Column(db.String(20), unique=True, nullable=True)
    roll_number  = db.Column(db.String(20), nullable=True)
    phone        = db.Column(db.String(20), nullable=True)
    email        = db.Column(db.String(100), nullable=True)
    pin          = db.Column(db.String(10),  nullable=True)   # portal PIN
    batch_id     = db.Column(db.Integer, db.ForeignKey('batches.id'), nullable=True)

    courses = db.relationship(
        "Course",
        secondary=enrollments,
        backref=db.backref("students", lazy="dynamic")
    )

    def __init__(self, first_name, last_name, age, joining_date,
                 phone=None, email=None, roll_number=None, batch_id=None, pin=None):
        self.first_name   = first_name
        self.last_name    = last_name
        self.age          = age
        self.joining_date = joining_date
        self.phone        = phone
        self.email        = email
        self.roll_number  = roll_number
        self.batch_id     = batch_id
        self.pin          = pin
        self.barcode_id   = generate_barcode()
