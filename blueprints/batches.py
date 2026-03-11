from flask import Blueprint, request, jsonify
from extension import db
from modules.batch import Batch
from modules.student import StudentProfile

batches_bp = Blueprint('batches_bp', __name__)

@batches_bp.route('/', methods=['GET'])
def api_get_batches():
    try:
        batches = Batch.query.all()
        return jsonify([{
            'id':          b.id,
            'name':        b.name,
            'description': b.description or '',
            'schedule':    b.schedule or '',
            'capacity':    b.capacity,
            'student_count': b.students.count(),
        } for b in batches]), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@batches_bp.route('/add', methods=['POST'])
def api_add_batch():
    try:
        data = request.get_json()
        if not data or not data.get('name', '').strip():
            return jsonify({'error': 'Batch name required'}), 400
        b = Batch(
            name        = data['name'].strip(),
            description = data.get('description', '').strip(),
            schedule    = data.get('schedule', '').strip(),
            capacity    = int(data.get('capacity', 30)),
        )
        db.session.add(b)
        db.session.commit()
        return jsonify({'message': 'Batch created', 'id': b.id}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@batches_bp.route('/<int:id>', methods=['PUT'])
def api_update_batch(id):
    try:
        b = Batch.query.get(id)
        if not b:
            return jsonify({'error': 'Batch not found'}), 404
        data = request.get_json()
        b.name        = data.get('name', b.name).strip()
        b.description = data.get('description', b.description or '').strip()
        b.schedule    = data.get('schedule', b.schedule or '').strip()
        b.capacity    = int(data.get('capacity', b.capacity))
        db.session.commit()
        return jsonify({'message': 'Batch updated'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@batches_bp.route('/<int:id>', methods=['DELETE'])
def api_delete_batch(id):
    try:
        b = Batch.query.get(id)
        if not b:
            return jsonify({'error': 'Batch not found'}), 404
        # Remove batch association from students first
        for s in b.students.all():
            s.batch_id = None
        db.session.delete(b)
        db.session.commit()
        return jsonify({'message': 'Batch deleted'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@batches_bp.route('/<int:id>/students', methods=['GET'])
def api_batch_students(id):
    try:
        b = Batch.query.get(id)
        if not b:
            return jsonify({'error': 'Batch not found'}), 404
        students = []
        for s in b.students.all():
            enrolled = [c.name for c in s.courses]
            students.append({
                'id':         s.id,
                'first_name': s.first_name,
                'last_name':  s.last_name,
                'barcode_id': s.barcode_id,
                'courses':    enrolled,
            })
        return jsonify(students), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── CSV Bulk Import ──────────────────────────────────────────────────
@batches_bp.route('/import-csv', methods=['POST'])
def api_import_batches_csv():
    """Bulk import batches. Columns: Name, Description, Schedule, Capacity"""
    import csv, io
    try:
        data = request.get_json()
        if not data or not data.get('csv_text','').strip():
            return jsonify({'error': 'csv_text required'}), 400

        rows = list(csv.DictReader(io.StringIO(data['csv_text'].strip())))
        if not rows:
            return jsonify({'error': 'No data rows'}), 400

        norm = {}
        for key in rows[0].keys():
            norm[key.strip().lower().replace(' ','_')] = key

        def get(row, *keys):
            for k in keys:
                v = row.get(norm.get(k,''), row.get(k,''))
                if v and str(v).strip(): return str(v).strip()
            return ''

        added = 0; skipped = 0; errors = []
        for i, row in enumerate(rows, 1):
            try:
                name = get(row,'name','batchname','batch_name','batch')
                if not name:
                    skipped += 1; errors.append(f'Row {i}: name required'); continue
                if Batch.query.filter(db.func.lower(Batch.name)==name.lower()).first():
                    skipped += 1; errors.append(f'Row {i}: "{name}" already exists'); continue

                cap_raw = get(row,'capacity','size','strength')
                cap = int(cap_raw) if cap_raw.isdigit() else 30

                db.session.add(Batch(
                    name        = name,
                    description = get(row,'description','desc','details'),
                    schedule    = get(row,'schedule','timing','time','timings'),
                    capacity    = cap,
                ))
                added += 1
            except Exception as e:
                errors.append(f'Row {i}: {str(e)}'); skipped += 1

        db.session.commit()
        return jsonify({'added': added, 'skipped': skipped, 'errors': errors[:10]}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
