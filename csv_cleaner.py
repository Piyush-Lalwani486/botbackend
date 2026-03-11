
import re
import csv
import io
from datetime import datetime
from typing import List, Dict, Any, Tuple

PHONE_RE   = re.compile(r'[\s\-\(\)\+]')
DATE_FMTS  = [
    '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d', '%Y-%m-%d',
    '%d.%m.%Y', '%d %m %Y', '%d/%m/%y', '%d-%m-%y',
    '%B %d, %Y', '%b %d, %Y', '%d %b %Y', '%d %B %Y',
    '%d%m%Y',
]
MONTH_MAP  = {
    'jan':'01','feb':'02','mar':'03','apr':'04','may':'05','jun':'06',
    'jul':'07','aug':'08','sep':'09','oct':'10','nov':'11','dec':'12',
}

COL_ALIASES = {
    'student_name':'StudentName','studentname':'StudentName','name':'StudentName',
    'student':'StudentName','pupil':'StudentName',
    'father_name':'FatherName','fathername':'FatherName','father':'FatherName',
    'fathers_name':'FatherName',
    'mother_name':'MotherName','mothername':'MotherName','mother':'MotherName',
    'roll_no':'RollNo','rollno':'RollNo','roll':'RollNo','roll_number':'RollNo',
    'id':'RollNo','student_id':'RollNo',
    'phone':'Phone','mobile':'Phone','contact':'Phone','phone_no':'Phone',
    'mobile_no':'Phone','contact_no':'Phone',
    'fees_paid':'FeesPaid','feespaid':'FeesPaid','paid':'FeesPaid','paid_amount':'FeesPaid',
    'fees_pending':'FeesPending','feespending':'FeesPending','pending':'FeesPending',
    'pending_amount':'FeesPending','due':'FeesPending','due_amount':'FeesPending',
    'total_fee':'TotalFee','totalfee':'TotalFee','total_fees':'TotalFee',
    'batch':'Batch','class':'Class','standard':'Class','grade':'Class',
    'attendance':'Attendance_2024','attendance_2024':'Attendance_2024',
    'present_days':'Attendance_2024',
    'salary':'MonthlySalary','monthly_salary':'MonthlySalary',
    'amount':'Amount','expense_amount':'Amount','cost':'Amount',
    'date':'Date','payment_date':'LastPaymentDate',
}

def clean_name(val: str) -> str:
    """Title-case names, strip extra spaces."""
    if not val or not val.strip():
        return val
    cleaned = re.sub(r'[^a-zA-Z\s\.\-]', '', val.strip())
    return ' '.join(word.capitalize() for word in cleaned.split())

def clean_phone(val: str) -> str:
    """Normalise Indian phone numbers to 10 digits."""
    if not val or not val.strip():
        return val
    digits = re.sub(r'[^\d]', '', val.strip())
    if digits.startswith('91') and len(digits) == 12:
        digits = digits[2:]
    if digits.startswith('0') and len(digits) == 11:
        digits = digits[1:]
    return digits if len(digits) == 10 else val.strip()

def clean_amount(val: str) -> str:
    """Remove ₹, commas, spaces from monetary values."""
    if not val or not val.strip():
        return '0'
    cleaned = re.sub(r'[₹,\s]', '', val.strip())
    cleaned = re.sub(r'[^\d\.]', '', cleaned)
    try:
        return str(int(float(cleaned))) if cleaned else '0'
    except ValueError:
        return '0'

def clean_date(val: str) -> str:
    """Normalise dates to YYYY-MM-DD."""
    if not val or not val.strip():
        return val
    s = val.strip()
    if re.match(r'^\d{4}-\d{2}-\d{2}$', s):
        return s
    for fmt in DATE_FMTS:
        try:
            return datetime.strptime(s, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    lower = s.lower()
    for mon, num in MONTH_MAP.items():
        lower = lower.replace(mon, num)
    for fmt in ['%d %m %Y', '%d/%m/%Y', '%d-%m-%Y']:
        try:
            return datetime.strptime(lower, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    return s  # return as-is if can't parse

def clean_attendance(val: str) -> str:
    """Normalise attendance to percentage string."""
    if not val or not val.strip():
        return val
    s = val.strip()
    if s.endswith('%'):
        try:
            pct = float(s.rstrip('%'))
            if 0 <= pct <= 100:
                return f"{pct:.0f}%"
        except ValueError:
            pass
    if '/' in s:
        parts = s.split('/')
        try:
            pct = (int(parts[0]) / int(parts[1])) * 100
            return f"{pct:.0f}%"
        except (ValueError, ZeroDivisionError):
            pass
    try:
        pct = float(s)
        if 0 <= pct <= 1:
            return f"{pct*100:.0f}%"
        if 0 <= pct <= 100:
            return f"{pct:.0f}%"
    except ValueError:
        pass
    return s

def clean_score(val: str) -> str:
    """Clean test scores — must be 0-100 integer."""
    if not val or not val.strip():
        return val
    s = re.sub(r'[^\d\.]', '', val.strip())
    try:
        n = float(s)
        if n <= 1.0 and n >= 0:
            n = n * 100
        n = max(0, min(100, round(n)))
        return str(n)
    except ValueError:
        return val.strip()

def clean_roll(val: str) -> str:
    """Uppercase roll numbers, strip spaces."""
    return val.strip().upper() if val else val

def clean_email(val: str) -> str:
    """Lowercase emails, strip spaces."""
    return val.strip().lower() if val else val

def clean_generic(val: str) -> str:
    """Basic trim and normalize whitespace."""
    if not val:
        return val
    return ' '.join(val.strip().split())

def detect_column_type(col: str) -> str:
    """Determine what kind of cleaner to apply based on column name."""
    low = col.lower().replace(' ', '_')

    if any(x in low for x in ['name', 'student', 'father', 'mother', 'designation', 'vendor', 'staff']):
        return 'name'
    if any(x in low for x in ['phone', 'mobile', 'contact']):
        return 'phone'
    if any(x in low for x in ['email', 'mail']):
        return 'email'
    if any(x in low for x in ['roll', 'rollno', 'id', 'staffid', 'expenseid']):
        return 'roll'
    if any(x in low for x in ['fee', 'paid', 'pending', 'salary', 'amount', 'cost',
                                'total', 'revenue', 'expense', 'price', 'payment']):
        return 'amount'
    if any(x in low for x in ['date', 'joining', 'dob']):
        return 'date'
    if any(x in low for x in ['attendance', 'present']):
        return 'attendance'
    if re.search(r'_t\d+$', low) or re.search(r'score|marks|test|result|phy|chem|math|bio', low):
        return 'score'

    return 'generic'

def clean_csv(csv_text: str) -> Dict[str, Any]:
    """
    Main function: receives raw CSV text, returns cleaned CSV + audit report.

    Returns dict:
        cleaned_csv   : str   — cleaned CSV text
        issues_found  : int   — total problems detected
        issues_fixed  : int   — total problems auto-fixed
        changes       : list  — list of {row, col, original, fixed, issue} dicts
        col_renames   : dict  — columns that were renamed
        duplicates    : list  — duplicate row numbers removed
        empty_rows    : int   — blank rows removed
        summary       : str   — human readable summary
    """
    if not csv_text or not csv_text.strip():
        return {'error': 'Empty CSV provided'}

    try:
        reader  = csv.DictReader(io.StringIO(csv_text))
        headers = reader.fieldnames or []
        rows    = list(reader)
    except Exception as e:
        return {'error': f'Could not parse CSV: {str(e)}'}

    if not headers or not rows:
        return {'error': 'CSV has no data'}

    changes       = []
    col_renames   = {}
    duplicates    = []
    issues_found  = 0
    issues_fixed  = 0

    new_headers = []
    header_map  = {}  # old → new
    for h in headers:
        clean_h = h.strip()
        alias   = COL_ALIASES.get(clean_h.lower().replace(' ', '_'))
        if alias and alias != clean_h:
            col_renames[clean_h] = alias
            header_map[h]        = alias
            new_headers.append(alias)
        else:
            header_map[h] = clean_h
            new_headers.append(clean_h)

    renamed_rows = []
    for row in rows:
        new_row = {}
        for old_h, new_h in header_map.items():
            new_row[new_h] = row.get(old_h, '')
        renamed_rows.append(new_row)
    rows = renamed_rows
    if col_renames:
        issues_found += len(col_renames)
        issues_fixed += len(col_renames)

    non_empty_rows = []
    empty_rows     = 0
    for row in rows:
        vals = [v.strip() for v in row.values() if v and v.strip()]
        if vals:
            non_empty_rows.append(row)
        else:
            empty_rows += 1
            issues_found += 1
            issues_fixed += 1
    rows = non_empty_rows

    seen     = set()
    deduped  = []
    for i, row in enumerate(rows):
        key = tuple(v.strip() for v in row.values())
        if key in seen:
            duplicates.append(i + 2)  # +2 for header row + 1-index
            issues_found += 1
            issues_fixed += 1
        else:
            seen.add(key)
            deduped.append(row)
    rows = deduped

    CLEANER_FN = {
        'name':       clean_name,
        'phone':      clean_phone,
        'email':      clean_email,
        'roll':       clean_roll,
        'amount':     clean_amount,
        'date':       clean_date,
        'attendance': clean_attendance,
        'score':      clean_score,
        'generic':    clean_generic,
    }

    col_types = {col: detect_column_type(col) for col in new_headers}
    cleaned_rows = []

    for row_idx, row in enumerate(rows):
        cleaned_row = {}
        for col in new_headers:
            orig = row.get(col, '')
            ctype = col_types[col]
            fn    = CLEANER_FN.get(ctype, clean_generic)
            fixed = fn(orig) if orig is not None else ''

            if fixed != orig and orig != '' and fixed != '':
                changes.append({
                    'row':      row_idx + 2,
                    'col':      col,
                    'original': orig,
                    'fixed':    fixed,
                    'type':     ctype,
                })
                issues_found += 1
                issues_fixed += 1

            cleaned_row[col] = fixed if fixed is not None else orig
        cleaned_rows.append(cleaned_row)

    has_roll = 'RollNo' in new_headers
    if has_roll:
        existing_rolls = [r['RollNo'] for r in cleaned_rows if r.get('RollNo','').strip()]
        prefix = ''
        max_num = 0
        for roll in existing_rolls:
            m = re.match(r'^([A-Za-z]+)(\d+)$', roll)
            if m:
                prefix = m.group(1)
                max_num = max(max_num, int(m.group(2)))
        for row in cleaned_rows:
            if not row.get('RollNo','').strip() and prefix:
                max_num += 1
                new_roll = f"{prefix}{max_num:03d}"
                changes.append({'row':'auto','col':'RollNo','original':'(empty)','fixed':new_roll,'type':'roll'})
                row['RollNo'] = new_roll
                issues_found += 1
                issues_fixed += 1

    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=new_headers, lineterminator='\n')
    writer.writeheader()
    writer.writerows(cleaned_rows)
    cleaned_csv = out.getvalue()

    parts = []
    if col_renames:
        parts.append(f"{len(col_renames)} column(s) renamed to standard format")
    if empty_rows:
        parts.append(f"{empty_rows} empty row(s) removed")
    if duplicates:
        parts.append(f"{len(duplicates)} duplicate row(s) removed")
    name_fixes  = sum(1 for c in changes if c['type']=='name')
    phone_fixes = sum(1 for c in changes if c['type']=='phone')
    amt_fixes   = sum(1 for c in changes if c['type']=='amount')
    date_fixes  = sum(1 for c in changes if c['type']=='date')
    att_fixes   = sum(1 for c in changes if c['type']=='attendance')
    score_fixes = sum(1 for c in changes if c['type']=='score')
    if name_fixes:  parts.append(f"{name_fixes} name(s) title-cased")
    if phone_fixes: parts.append(f"{phone_fixes} phone number(s) normalised to 10 digits")
    if amt_fixes:   parts.append(f"{amt_fixes} amount(s) cleaned (removed ₹, commas)")
    if date_fixes:  parts.append(f"{date_fixes} date(s) normalised to YYYY-MM-DD")
    if att_fixes:   parts.append(f"{att_fixes} attendance value(s) normalised to %")
    if score_fixes: parts.append(f"{score_fixes} score(s) validated (0–100 range)")

    summary = '. '.join(parts) + '.' if parts else 'No issues found — data looks clean!'

    return {
        'cleaned_csv':  cleaned_csv,
        'issues_found': issues_found,
        'issues_fixed': issues_fixed,
        'changes':      changes[:100],   # cap at 100 for response size
        'col_renames':  col_renames,
        'duplicates':   duplicates,
        'empty_rows':   empty_rows,
        'total_rows':   len(cleaned_rows),
        'columns':      new_headers,
        'summary':      summary,
    }

def validate_csv(csv_text: str) -> Dict[str, Any]:
    """
    Quickly scan CSV for issues WITHOUT fixing them.
    Returns a preview of problems found.
    """
    if not csv_text or not csv_text.strip():
        return {'error': 'Empty CSV'}

    try:
        reader  = csv.DictReader(io.StringIO(csv_text))
        headers = reader.fieldnames or []
        rows    = list(reader)
    except Exception as e:
        return {'error': str(e)}

    issues = []
    total  = len(rows)

    for h in headers:
        if not h.strip() or h.startswith('Unnamed'):
            issues.append({'type':'column','msg':f'Unnamed column detected: "{h}"'})

    seen = set()
    for i, row in enumerate(rows):
        key = tuple(v.strip() for v in row.values())
        if key in seen:
            issues.append({'type':'duplicate','msg':f'Duplicate row at row {i+2}'})
        seen.add(key)

    for i, row in enumerate(rows[:20]):
        for col, val in row.items():
            if not col: continue
            ctype = detect_column_type(col)
            if ctype == 'phone' and val.strip():
                digits = re.sub(r'[^\d]','',val)
                if len(digits) not in (10,12):
                    issues.append({'type':'phone','msg':f'Row {i+2}: Phone "{val}" may be invalid'})
            if ctype == 'amount' and val.strip():
                if re.search(r'[₹,]', val):
                    issues.append({'type':'format','msg':f'Row {i+2}: Amount "{val}" has currency symbols'})
            if ctype == 'name' and val.strip():
                if val.strip() != val.strip().title() and val.strip().lower() != val.strip():
                    issues.append({'type':'case','msg':f'Row {i+2}: Name "{val}" may need title case'})

    renameable = {h: COL_ALIASES.get(h.lower().replace(' ','_')) for h in headers
                  if COL_ALIASES.get(h.lower().replace(' ','_')) and h != COL_ALIASES.get(h.lower().replace(' ','_'))}

    return {
        'total_rows':   total,
        'total_cols':   len(headers),
        'issues':       issues[:30],
        'issue_count':  len(issues),
        'renameable_cols': renameable,
        'is_clean':     len(issues) == 0,
    }
