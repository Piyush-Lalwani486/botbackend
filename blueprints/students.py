"""
students.py — Student API with smart batch+course roll numbers

Roll Number Format:  {BATCH_CODE}-{COURSE_CODE}-{NNN}
  Examples:
    JEE25-PCM-001   (JEE 2025 batch, PCM course, 1st student)
    NEET25-PCB-003  (NEET 2025 batch, PCB course, 3rd student)
    MORN-GEN-012    (Morning batch, General course, 12th student)
    FF-GEN-007      (No batch assigned, General, 7th student)

The counter NNN resets independently per batch+course combination.
"""
import os, csv, io, random, string, re
from flask import Blueprint, request, jsonify, make_response
from extension import db
from modules.student import StudentProfile, generate_barcode
from modules.courses import Course
from modules.batch import Batch
from datetime import datetime

student_bp = Blueprint('student_bp', __name__)

DATA_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'data')

def _data_path(filename):
    return os.path.join(DATA_DIR, filename)

# ── Roll Number Logic ─────────────────────────────────────────────

def _batch_code(batch_name: str) -> str:
    """
    Convert batch name to a short uppercase code (max 6 chars).
    Examples:
      'JEE 2025'        → 'JEE25'
      'NEET 2024'       → 'NEET24'
      'Morning Batch'   → 'MORN'
      'PCM Advanced'    → 'PCMA'
      'Dropper 2025'    → 'DROP25'
    """
    if not batch_name:
        return "FF"
    name = batch_name.strip().upper()
    # Extract 2-digit year if present
    year_match = re.search(r'\b(20)?(\d{2})\b', name)
    year_suffix = year_match.group(2) if year_match else ""
    # Remove year and common words from name
    cleaned = re.sub(r'\b20\d{2}\b', '', name)
    cleaned = re.sub(r'\b(BATCH|CLASS|GROUP|SECTION)\b', '', cleaned)
    cleaned = re.sub(r'[^A-Z0-9]', '', cleaned)
    # Take first 4 meaningful chars
    base = cleaned[:4] if len(cleaned) >= 4 else cleaned
    code = (base + year_suffix)[:6]
    return code or "FF"

def _course_code(courses: list) -> str:
    """
    Convert course list to a short code (max 4 chars).
    Examples:
      ['Physics', 'Chemistry', 'Maths'] → 'PCM'
      ['Physics', 'Chemistry', 'Biology'] → 'PCB'
      ['Mathematics']                    → 'MATH'
      ['English', 'Hindi']               → 'EH'
    """
    if not courses:
        return "GEN"

    # Special well-known combos
    names = [c.upper() for c in courses]
    has = lambda x: any(x in n for n in names)

    if has('PHYSIC') and has('CHEM') and (has('MATH') or has('MATHS')):
        return 'PCM'
    if has('PHYSIC') and has('CHEM') and has('BIO'):
        return 'PCB'
    if has('PHYSIC') and has('CHEM') and has('MATH') and has('BIO'):
        return 'PCMB'
    if has('MATH') and has('COMPUT'):
        return 'MCS'

    # Generate from first letters of each course word
    parts = []
    for course_name in courses[:4]:        # max 4 courses in code
        words = re.sub(r'[^A-Z0-9 ]', '', course_name.upper()).split()
        if words:
            parts.append(words[0][0])      # first letter of first word
    code = ''.join(parts)[:4]
    return code.upper() if code else "GEN"

def _next_roll_seq(batch_code: str, course_code: str) -> int:
    """
    Find the next available sequence number for this batch+course prefix.
    Scans existing roll numbers in the DB.
    """
    prefix = f"{batch_code}-{course_code}-"
    existing = StudentProfile.query.filter(
        StudentProfile.roll_number.like(f"{prefix}%")
    ).with_entities(StudentProfile.roll_number).all()

    max_num = 0
    for (roll,) in existing:
        if roll and roll.startswith(prefix):
            tail = roll[len(prefix):]
            if tail.isdigit():
                max_num = max(max_num, int(tail))
    return max_num + 1

def gen_roll(batch_id=None, course_ids=None) -> str:
    """
    Generate a unique roll number based on batch and course.
    Format: BATCHCODE-COURSECODE-NNN
    """
    # Resolve batch name
    batch_name = ""
    if batch_id:
        b = Batch.query.get(batch_id)
        if b:
            batch_name = b.name

    # Resolve course names
    course_names = []
    if course_ids:
        for cid in course_ids:
            c = Course.query.get(cid)
            if c:
                course_names.append(c.name)

    b_code = _batch_code(batch_name)
    c_code = _course_code(course_names)
    seq    = _next_roll_seq(b_code, c_code)
    return f"{b_code}-{c_code}-{seq:03d}"

def _gen_pin(phone: str) -> str:
    """PIN = last 4 digits of phone, or random 4 digits."""
    digits = ''.join(c for c in (phone or '') if c.isdigit())
    return digits[-4:] if len(digits) >= 4 else ''.join(random.choices(string.digits, k=4))

# ── CSV Sync ──────────────────────────────────────────────────────

CSV_FIELDNAMES = [
    "RollNo","StudentName","Batch","BatchYear","Class","JoiningDate",
    "Phone","PIN","Email","Status","SubjectType",
    "TotalFee","FeesPaid","FeesPending","LastPaymentDate","PaymentMode","LastPaymentAmount",
    "Attendance_2024","Attendance_2023",
    "Phy_2024_T1","Phy_2024_T2","Phy_2024_T3","Phy_2024_T4","Phy_2024_T5","Phy_2024_T6",
    "Chem_2024_T1","Chem_2024_T2","Chem_2024_T3","Chem_2024_T4","Chem_2024_T5","Chem_2024_T6",
    "Math_Bio_2024_T1","Math_Bio_2024_T2","Math_Bio_2024_T3","Math_Bio_2024_T4","Math_Bio_2024_T5","Math_Bio_2024_T6",
    "Phy_2023_T1","Phy_2023_T2","Phy_2023_T3","Phy_2023_T4",
    "Chem_2023_T1","Chem_2023_T2","Chem_2023_T3","Chem_2023_T4",
    "Math_Bio_2023_T1","Math_Bio_2023_T2","Math_Bio_2023_T3","Math_Bio_2023_T4",
]

def _student_to_csv_row(s: StudentProfile) -> dict:
    enrolled = [c.name for c in s.courses] if s.courses else []
    subject_type = _course_code(enrolled)
    row = {k: "" for k in CSV_FIELDNAMES}
    row.update({
        "RollNo":      s.roll_number or "",
        "StudentName": f"{s.first_name} {s.last_name}".strip(),
        "Batch":       s.batch.name if s.batch else "",
        "BatchYear":   str(datetime.now().year),
        "JoiningDate": s.joining_date.isoformat() if s.joining_date else "",
        "Phone":       s.phone or "",
        "PIN":         s.pin or "",
        "Email":       s.email or "",
        "Status":      "Active",
        "SubjectType": subject_type,
    })
    return row

def _sync_csv_append(student: StudentProfile):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        path = _data_path("students_data.csv")
        new_row = _student_to_csv_row(student)
        roll = new_row["RollNo"]

        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                old_fieldnames = reader.fieldnames or CSV_FIELDNAMES
                rows = list(reader)
            # Update or append
            updated = False
            for r in rows:
                if r.get("RollNo","").strip() == roll:
                    for k in new_row:
                        if new_row[k]:          # only overwrite non-empty values
                            r[k] = new_row[k]
                    updated = True; break
            if not updated:
                rows.append(new_row)
            # Preserve any extra columns from the original file
            all_fields = list(dict.fromkeys(list(old_fieldnames) + CSV_FIELDNAMES))
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=all_fields, extrasaction="ignore")
                w.writeheader()
                for r in rows:
                    for k in all_fields:
                        r.setdefault(k, "")
                    w.writerow(r)
        else:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
                w.writeheader()
                w.writerow(new_row)
    except Exception as e:
        print(f"CSV sync error: {e}")

def _sync_csv_delete(roll_number: str):
    try:
        path = _data_path("students_data.csv")
        if not os.path.exists(path): return
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fields = reader.fieldnames or CSV_FIELDNAMES
            rows = list(reader)
        rows = [r for r in rows if r.get("RollNo","").strip() != roll_number]
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader(); w.writerows(rows)
    except Exception as e:
        print(f"CSV delete error: {e}")

# ── GET all students ──────────────────────────────────────────────
@student_bp.route("/", methods=["GET"])
def api_get_students():
    try:
        students = StudentProfile.query.order_by(StudentProfile.id).all()
        result = []
        for s in students:
            enrolled = [c.name for c in s.courses] if s.courses else []
            result.append({
                "id": s.id, "first_name": s.first_name, "last_name": s.last_name,
                "age": s.age, "joining_date": s.joining_date.isoformat() if s.joining_date else None,
                "courses": enrolled, "course": enrolled[0] if enrolled else None,
                "status": "enrolled" if enrolled else "unenrolled",
                "barcode_id": s.barcode_id, "roll_number": s.roll_number,
                "phone": s.phone, "email": s.email, "pin": s.pin,
                "batch_id": s.batch_id, "batch_name": s.batch.name if s.batch else None,
            })
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ── ADD student ───────────────────────────────────────────────────
@student_bp.route("/add", methods=["POST"])
def api_add_student():
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Invalid request body"}), 400

        phone = data.get("phone", "").strip()
        email = data.get("email", "").strip()
        if not phone:
            return jsonify({"error": "Phone number is required"}), 400
        if not email:
            return jsonify({"error": "Email address is required"}), 400

        joining_date = None
        if data.get("joining_date"):
            joining_date = datetime.strptime(data["joining_date"], "%Y-%m-%d").date()

        batch_id   = int(data["batch_id"]) if data.get("batch_id") and data["batch_id"] != "none" else None
        course_ids = data.get("course_ids", [])
        pin        = _gen_pin(phone)

        # Generate roll number before creating student (needs batch+course info)
        manual_roll = data.get("roll_number", "").strip()
        if not manual_roll:
            roll_number = gen_roll(batch_id=batch_id, course_ids=course_ids)
        else:
            roll_number = manual_roll

        # Check for duplicate roll
        if StudentProfile.query.filter_by(roll_number=roll_number).first():
            # Roll exists — auto-gen a new one regardless
            roll_number = gen_roll(batch_id=batch_id, course_ids=course_ids)

        student = StudentProfile(
            first_name   = data.get("first_name", "").strip(),
            last_name    = data.get("last_name",  "").strip(),
            age          = int(data.get("age", 18)),
            joining_date = joining_date,
            phone        = phone,
            email        = email,
            pin          = pin,
            roll_number  = roll_number,
            batch_id     = batch_id,
        )
        db.session.add(student)
        db.session.flush()

        for cid in course_ids:
            c = Course.query.get(cid)
            if c and c not in student.courses:
                student.courses.append(c)

        db.session.commit()
        _sync_csv_append(student)

        batch_name   = student.batch.name if student.batch else "No batch"
        course_names = [c.name for c in student.courses]

        return jsonify({
            "message":    "Student added",
            "id":         student.id,
            "barcode_id": student.barcode_id,
            "roll_number": student.roll_number,
            "pin":         pin,
            "batch":       batch_name,
            "courses":     course_names,
            "note": (
                f"Roll: {student.roll_number} | PIN: {pin} | "
                f"Batch: {batch_name} | Course: {', '.join(course_names) or 'None'}"
            )
        }), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

# ── UPDATE student ────────────────────────────────────────────────
@student_bp.route("/<int:id>", methods=["PUT"])
def api_update_student(id):
    try:
        student = StudentProfile.query.get(id)
        if not student:
            return jsonify({"error": "Student not found"}), 404

        data = request.get_json() or {}
        old_roll = student.roll_number

        student.first_name = data.get("first_name", student.first_name).strip()
        student.last_name  = data.get("last_name",  student.last_name).strip()
        student.age        = int(data.get("age", student.age))
        student.phone      = data.get("phone", student.phone or "").strip() or None
        student.email      = data.get("email", student.email or "").strip() or None

        if data.get("batch_id") and data["batch_id"] != "none":
            student.batch_id = int(data["batch_id"])
        elif "batch_id" in data and data["batch_id"] in ("none", None, ""):
            student.batch_id = None

        if data.get("joining_date"):
            student.joining_date = datetime.strptime(data["joining_date"], "%Y-%m-%d").date()

        course_ids = data.get("course_ids")
        if course_ids is not None:
            student.courses = []
            for cid in course_ids:
                c = Course.query.get(cid)
                if c: student.courses.append(c)
            db.session.flush()

        # If roll number was manually set, honour it; otherwise regenerate if batch/course changed
        manual_roll = data.get("roll_number", "").strip()
        if manual_roll:
            student.roll_number = manual_roll
        elif not old_roll:
            # Never had a roll number — generate one now
            new_course_ids = [c.id for c in student.courses]
            student.roll_number = gen_roll(batch_id=student.batch_id, course_ids=new_course_ids)

        db.session.commit()

        # Update CSV (remove old entry if roll changed)
        if old_roll and old_roll != student.roll_number:
            _sync_csv_delete(old_roll)
        _sync_csv_append(student)

        return jsonify({"message": "Student updated", "roll_number": student.roll_number}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

# ── DELETE student ────────────────────────────────────────────────
@student_bp.route("/<int:id>", methods=["DELETE"])
def api_delete_student(id):
    try:
        student = StudentProfile.query.get(id)
        if not student:
            return jsonify({"error": "Student not found"}), 404
        roll = student.roll_number or ""
        db.session.delete(student)
        db.session.commit()
        if roll: _sync_csv_delete(roll)
        return jsonify({"message": "Student deleted"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

# ── GET all courses ───────────────────────────────────────────────
@student_bp.route("/courses/all", methods=["GET"])
def api_get_all_courses():
    try:
        return jsonify([{"id": c.id, "name": c.name} for c in Course.query.all()]), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ── Enrollment ────────────────────────────────────────────────────
@student_bp.route("/<int:id>/enrollment", methods=["PATCH"])
def api_toggle_enrollment(id):
    try:
        student = StudentProfile.query.get(id)
        if not student: return jsonify({"error": "Student not found"}), 404
        data = request.get_json() or {}
        student.courses = []
        for cid in data.get("course_ids", []):
            c = Course.query.get(cid)
            if c: student.courses.append(c)
        db.session.commit()
        enrolled = [c.name for c in student.courses]
        return jsonify({"message": "Enrollment updated",
                        "status": "enrolled" if enrolled else "unenrolled",
                        "courses": enrolled}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

# ── Barcode lookup ────────────────────────────────────────────────
@student_bp.route("/barcode/<barcode_id>", methods=["GET"])
def api_get_by_barcode(barcode_id):
    try:
        student = StudentProfile.query.filter_by(barcode_id=barcode_id).first()
        if not student: return jsonify({"error": "Student not found"}), 404
        return jsonify({
            "id": student.id, "first_name": student.first_name, "last_name": student.last_name,
            "barcode_id": student.barcode_id,
            "batch_name": student.batch.name if student.batch else None,
            "courses": [c.name for c in student.courses],
            "roll_number": student.roll_number,
        }), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ── Regenerate barcode ────────────────────────────────────────────
@student_bp.route("/<int:id>/regenerate-barcode", methods=["POST"])
def api_regen_barcode(id):
    try:
        student = StudentProfile.query.get(id)
        if not student: return jsonify({"error": "Student not found"}), 404
        student.barcode_id = generate_barcode()
        db.session.commit()
        return jsonify({"barcode_id": student.barcode_id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

# ── Reset PIN ─────────────────────────────────────────────────────
@student_bp.route("/<int:id>/reset-pin", methods=["POST"])
def api_reset_pin(id):
    try:
        student = StudentProfile.query.get(id)
        if not student: return jsonify({"error": "Student not found"}), 404
        new_pin = _gen_pin(student.phone or "")
        student.pin = new_pin
        db.session.commit()
        _sync_csv_append(student)
        return jsonify({"pin": new_pin, "message": "PIN reset successfully"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

# ── Preview roll number (before saving) ──────────────────────────
@student_bp.route("/preview-roll", methods=["POST"])
def api_preview_roll():
    """Return what roll number would be generated for given batch+courses."""
    data       = request.get_json() or {}
    batch_id   = int(data["batch_id"]) if data.get("batch_id") and data["batch_id"] != "none" else None
    course_ids = data.get("course_ids", [])
    roll       = gen_roll(batch_id=batch_id, course_ids=course_ids)
    b = Batch.query.get(batch_id) if batch_id else None
    courses = [Course.query.get(cid) for cid in course_ids]
    return jsonify({
        "roll":         roll,
        "batch_code":   _batch_code(b.name if b else ""),
        "course_code":  _course_code([c.name for c in courses if c]),
        "batch_name":   b.name if b else "No batch",
        "course_names": [c.name for c in courses if c],
    })

# ── Export students as CSV ────────────────────────────────────────
@student_bp.route("/export-csv", methods=["GET"])
def api_export_students_csv():
    try:
        students = StudentProfile.query.order_by(StudentProfile.roll_number).all()
        output   = io.StringIO()
        fields   = ["roll_number","first_name","last_name","age","joining_date",
                    "phone","email","pin","batch_name","courses","barcode_id","status"]
        w = csv.DictWriter(output, fieldnames=fields)
        w.writeheader()
        for s in students:
            enrolled = ";".join(c.name for c in s.courses) if s.courses else ""
            w.writerow({
                "roll_number": s.roll_number or "",
                "first_name":  s.first_name, "last_name": s.last_name,
                "age":         s.age,
                "joining_date": s.joining_date.isoformat() if s.joining_date else "",
                "phone":       s.phone or "", "email": s.email or "", "pin": s.pin or "",
                "batch_name":  s.batch.name if s.batch else "",
                "courses":     enrolled, "barcode_id": s.barcode_id or "",
                "status":      "enrolled" if s.courses else "unenrolled",
            })
        resp = make_response(output.getvalue())
        resp.headers["Content-Type"] = "text/csv; charset=utf-8"
        resp.headers["Content-Disposition"] = 'attachment; filename="students_export.csv"'
        return resp
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ── Bulk CSV import ───────────────────────────────────────────────
@student_bp.route("/import-csv", methods=["POST"])
def api_import_students_csv():
    try:
        data = request.get_json()
        if not data or not data.get("csv_text","").strip():
            return jsonify({"error": "csv_text is required"}), 400
        rows = list(csv.DictReader(io.StringIO(data["csv_text"].strip())))
        if not rows: return jsonify({"error": "CSV has no data rows"}), 400

        norm = {k.strip().lower().replace(" ","_").replace("-","_"): k for k in rows[0].keys()}

        def get(row, *keys):
            for k in keys:
                v = row.get(norm.get(k,""), row.get(k,""))
                if v and str(v).strip(): return str(v).strip()
            return ""

        added = 0; skipped = 0; errors = []
        for i, row in enumerate(rows, 1):
            try:
                name_raw = get(row,"firstname","first_name","studentname","name")
                parts = name_raw.split()
                fn = parts[0] if parts else ""
                ln = " ".join(parts[1:]) if len(parts) > 1 else ""
                if not fn: skipped += 1; errors.append(f"Row {i}: missing name"); continue

                age_raw  = get(row,"age")
                age      = int(age_raw) if age_raw.isdigit() else 18
                jd_raw   = get(row,"joiningdate","joining_date","date")
                joining_date = None
                for fmt in ["%Y-%m-%d","%d/%m/%Y","%d-%m-%Y"]:
                    try: joining_date = datetime.strptime(jd_raw, fmt).date(); break
                    except: pass

                batch_name = get(row,"batchname","batch_name","batch")
                batch_id   = None
                if batch_name:
                    b = Batch.query.filter(db.func.lower(Batch.name)==batch_name.lower()).first()
                    if b: batch_id = b.id

                phone = get(row,"phone","mobile","contact")
                email = get(row,"email","mail")
                pin   = _gen_pin(phone) if phone else ''.join(random.choices(string.digits, k=4))

                # Course resolution
                course_ids   = []
                courses_raw  = get(row,"courses","course","subjecttype")
                if courses_raw:
                    for cname in [c.strip() for c in courses_raw.replace("/",";").split(";") if c.strip()]:
                        c = Course.query.filter(db.func.lower(Course.name)==cname.lower()).first()
                        if c: course_ids.append(c.id)

                # Roll number
                manual_roll = get(row,"rollnumber","roll_number","roll","rollno","roll_no","rollno")
                roll_number = manual_roll if manual_roll else gen_roll(batch_id=batch_id, course_ids=course_ids)

                student = StudentProfile(
                    first_name=fn, last_name=ln, age=age, joining_date=joining_date,
                    phone=phone or None, email=email or None, pin=pin,
                    roll_number=roll_number, batch_id=batch_id,
                )
                db.session.add(student)
                db.session.flush()

                for cid in course_ids:
                    c = Course.query.get(cid)
                    if c and c not in student.courses: student.courses.append(c)

                added += 1
            except Exception as e:
                errors.append(f"Row {i}: {str(e)}"); skipped += 1

        db.session.commit()
        return jsonify({"added": added, "skipped": skipped, "errors": errors[:10]}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500
