from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session, make_response, send_file
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, date, timedelta
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import os
import csv
import io
import pandas as pd




app = Flask(__name__)
# Generate a secret key or fallback
app.secret_key = os.environ.get('SECRET_KEY', 'attendance_secret_key')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///attendance.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# ── ADMIN CREDENTIALS SETUP ─────────────────────
# We hardcode the admin username and password hash.
# In a production environment, these can be set via environment variables.
ADMIN_USERNAME = os.environ.get('ADMIN_USERNAME', 'admin')
ADMIN_PASSWORD_HASH = os.environ.get('ADMIN_PASSWORD_HASH', generate_password_hash('admin123'))

# ── MODELS ──────────────────────────────────────

class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    regd_no = db.Column(db.String(50), unique=True, nullable=False)

    @property
    def last4(self):
        return self.regd_no[-4:]

class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    date = db.Column(db.Date, nullable=False, default=date.today)
    status = db.Column(db.String(10), nullable=False)
    student = db.relationship('Student', backref='attendances')

# ── DECORATOR ───────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('logged_in'):
            flash('Unauthorized access. Please log in.', 'danger')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# ── ROUTES ──────────────────────────────────────

@app.route('/')
def index():
    # Get all unique dates that have attendance logs
    dates = db.session.query(Attendance.date).distinct().order_by(Attendance.date.desc()).all()
    dates = [d[0] for d in dates]

    # Selected date (default = today)
    selected_date_str = request.args.get('date', str(date.today()))
    try:
        selected_date = datetime.strptime(selected_date_str, '%Y-%m-%d').date()
    except ValueError:
        selected_date = date.today()

    # Add today to dates if not present
    if date.today() not in dates:
        dates.insert(0, date.today())
    elif len(dates) > 0 and dates[0] != date.today():
        dates.insert(0, date.today())

    # Get attendance for selected date
    records = Attendance.query.filter_by(date=selected_date).all()
    marked_ids = [r.student_id for r in records]

    # Count per date for cards
    date_counts = {}
    for d in dates:
        date_counts[d] = Attendance.query.filter_by(date=d).count()

    students = Student.query.all()

    # Calculate dates for the current week (Monday to Saturday)
    today_dt = date.today()
    monday_dt = today_dt - timedelta(days=today_dt.weekday())
    week_days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
    week_dates = [monday_dt + timedelta(days=i) for i in range(6)]
    
    # Query database for present counts for each weekday
    weekly_trends = []
    for d in week_dates:
        count = Attendance.query.filter_by(date=d, status='Present').count()
        weekly_trends.append(count)

    return render_template('index.html',
        dates=dates,
        selected_date=selected_date,
        records=records,
        marked_ids=marked_ids,
        date_counts=date_counts,
        students=students,
        today=date.today(),
        is_login_page=False,
        weekly_days=week_days,
        weekly_trends=weekly_trends
    )

@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('logged_in'):
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        
        # Verify credentials securely
        if username == ADMIN_USERNAME and check_password_hash(ADMIN_PASSWORD_HASH, password):
            session['logged_in'] = True
            session['admin_user'] = username
            flash('Logged in successfully as Admin!', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Incorrect username or password! Please try again.', 'danger')
            return redirect(url_for('login'))
            
    return render_template('login.html', is_login_page=True)

@app.route('/logout')
def logout():
    session.pop('logged_in', None)
    session.pop('admin_user', None)
    flash('Logged out successfully.', 'info')
    return redirect(url_for('index'))

@app.route('/fetch_student', methods=['POST'])
def fetch_student():
    last4 = request.form.get('last4', '').strip()
    # Search for matching student with last 4 digits
    student = Student.query.filter(Student.regd_no.like(f'%{last4}')).first()
    if student:
        # Check if already marked today
        already = Attendance.query.filter_by(
            student_id=student.id, date=date.today()).first()
        if already:
            return jsonify({
                'found': True,
                'already': True,
                'name': student.name,
                'regd_no': student.regd_no,
                'status': already.status
            })
        return jsonify({
            'found': True,
            'already': False,
            'name': student.name,
            'regd_no': student.regd_no
        })
    return jsonify({'found': False})

@app.route('/mark', methods=['POST'])
@login_required
def mark_attendance():
    last4 = request.form.get('last4', '').strip()
    status = request.form.get('status')
    today = date.today()

    student = Student.query.filter(Student.regd_no.like(f'%{last4}')).first()
    if not student:
        flash(f'Student with last 4 digits "{last4}" not found!', 'danger')
        return redirect(url_for('index'))

    already = Attendance.query.filter_by(student_id=student.id, date=today).first()
    if already:
        flash(f'{student.name} already marked {already.status} today!', 'warning')
        return redirect(url_for('index'))

    record = Attendance(student_id=student.id, status=status, date=today)
    db.session.add(record)
    db.session.commit()
    flash(f'{student.name} marked {status}!', 'success')
    return redirect(url_for('index'))

@app.route('/delete/<int:id>')
@login_required
def delete_record(id):
    record = Attendance.query.get_or_404(id)
    db.session.delete(record)
    db.session.commit()
    flash('Record deleted!', 'success')
    return redirect(url_for('index'))

# ── ADMIN DASHBOARD ROUTES ──────────────────────

@app.route('/admin')
@login_required
def admin_dashboard():
    students = Student.query.order_by(Student.name.asc()).all()
    total_students = len(students)
    today_str = date.today().strftime('%Y-%m-%d')
    return render_template('admin.html',
        students=students,
        total_students=total_students,
        today_str=today_str,
        is_login_page=False
    )

@app.route('/admin/upload_csv', methods=['POST'])
@login_required
def upload_csv():
    if 'file' not in request.files:
        flash('No file part in the request.', 'danger')
        return redirect(url_for('admin_dashboard'))
    
    file = request.files['file']
    if file.filename == '':
        flash('No file selected.', 'danger')
        return redirect(url_for('admin_dashboard'))
        
    if not file.filename.endswith('.csv'):
        flash('Invalid file format. Please upload a CSV file.', 'danger')
        return redirect(url_for('admin_dashboard'))
        
    try:
        # Read the uploaded file stream as text
        stream = io.StringIO(file.stream.read().decode("utf-8"), newline=None)
        reader = csv.DictReader(stream)
        
        # Verify required headers
        if not reader.fieldnames:
            flash('CSV file is empty or corrupted.', 'danger')
            return redirect(url_for('admin_dashboard'))
            
        headers = [h.strip() for h in reader.fieldnames]
        if 'Name' not in headers or 'Regd_No' not in headers:
            flash("Invalid CSV structure. Must contain 'Name' and 'Regd_No' columns.", "danger")
            return redirect(url_for('admin_dashboard'))
            
        students_added = 0
        duplicates = 0
        
        for row in reader:
            # Handle headers with potential whitespace
            name = row.get('Name', '').strip()
            regd_no = row.get('Regd_No', '').strip()
            
            if not name or not regd_no:
                continue  # Skip incomplete rows
                
            # Check if student already exists in the system
            existing = Student.query.filter_by(regd_no=regd_no).first()
            if existing:
                duplicates += 1
                continue
                
            student = Student(name=name, regd_no=regd_no)
            db.session.add(student)
            students_added += 1
            
        if students_added > 0:
            db.session.commit()
            msg = f"Successfully imported {students_added} students."
            if duplicates > 0:
                msg += f" Skipped {duplicates} duplicate registration numbers."
            flash(msg, "success")
        elif duplicates > 0:
            flash(f"No new students were added. All {duplicates} students in the CSV already exist.", "warning")
        else:
            flash("No valid student records found in the CSV file.", "warning")
            
    except Exception as e:
        db.session.rollback()
        flash(f"Error parsing CSV file: {str(e)}", "danger")
        
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/delete_student/<int:id>', methods=['POST'])
@login_required
def delete_student(id):
    student = Student.query.get_or_404(id)
    try:
        # Cascade delete attendance records of this student
        Attendance.query.filter_by(student_id=student.id).delete()
        db.session.delete(student)
        db.session.commit()
        flash(f"Student '{student.name}' and all associated attendance records deleted successfully.", 'success')
    except Exception as e:
        db.session.rollback()
        flash(f"Error deleting student: {str(e)}", 'danger')
    return redirect(url_for('admin_dashboard'))

@app.route('/mark_all_absent/<date_str>', methods=['POST'])
@login_required
def mark_all_absent(date_str):
    try:
        target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        flash('Invalid date format.', 'danger')
        return redirect(url_for('index'))

    students = Student.query.all()
    records = Attendance.query.filter_by(date=target_date).all()
    marked_ids = {r.student_id for r in records}
    
    unmarked_students = [s for s in students if s.id not in marked_ids]
    
    if not unmarked_students:
        flash('All students are already marked for this date.', 'warning')
        return redirect(url_for('index', date=date_str))
        
    try:
        for student in unmarked_students:
            attendance = Attendance(student_id=student.id, status='Absent', date=target_date)
            db.session.add(attendance)
        db.session.commit()
        flash(f"Marked {len(unmarked_students)} remaining students as Absent.", 'success')
    except Exception as e:
        db.session.rollback()
        flash(f"Error marking remaining students: {str(e)}", 'danger')
        
    return redirect(url_for('index', date=date_str))

@app.route('/export/<date_str>')
@login_required
def export_csv(date_str):
    try:
        export_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        flash('Invalid date format.', 'danger')
        return redirect(url_for('admin_dashboard'))
        
    records = Attendance.query.filter_by(date=export_date).all()
    
    # Generate CSV response dynamically
    si = io.StringIO()
    cw = csv.writer(si)
    cw.writerow(['Student Name', 'Registration Number', 'Date', 'Status'])
    
    for r in records:
        cw.writerow([r.student.name, r.student.regd_no, r.date.strftime('%Y-%m-%d'), r.status])
        
    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = f"attachment; filename=attendance_{date_str}.csv"
    output.headers["Content-Type"] = "text/csv"
    return output

@app.route('/export_weekly_excel')
@login_required
def export_weekly_excel():
    try:
        # Calculate dates for the current week (Monday to Saturday)
        today_dt = date.today()
        monday_dt = today_dt - timedelta(days=today_dt.weekday())
        week_days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
        week_dates = [monday_dt + timedelta(days=i) for i in range(6)]
        date_to_day = {d: w for d, w in zip(week_dates, week_days)}
        
        students = Student.query.order_by(Student.name.asc()).all()
        if not students:
            flash('No students in the database to export.', 'warning')
            return redirect(url_for('index'))
            
        # Fetch all attendance records for this week
        records = Attendance.query.filter(Attendance.date.in_(week_dates)).all()
        
        # Create a mapping of (student_id, day_name) -> status
        attendance_map = {}
        for r in records:
            day_name = date_to_day.get(r.date)
            if day_name:
                attendance_map[(r.student_id, day_name)] = r.status
                
        # Build the list of dictionaries for pandas
        data = []
        for idx, student in enumerate(students, 1):
            row = {
                'Sl No': idx,
                'Regd No': student.regd_no,
                'Name': student.name
            }
            present_count = 0
            for day in week_days:
                status = attendance_map.get((student.id, day))
                if status == 'Present':
                    row[day] = '✔️'
                    present_count += 1
                else:
                    row[day] = '❌' # unmarked/Absent
            row['Total'] = f"{present_count}/6"
            data.append(row)
            
        df = pd.DataFrame(data)
        
        # Define columns order
        cols = ['Sl No', 'Regd No', 'Name'] + week_days + ['Total']
        df = df[cols]
        
        # Write to Excel in memory using BytesIO
        out = io.BytesIO()
        with pd.ExcelWriter(out, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Weekly Attendance')
            
        out.seek(0)
        
        return send_file(
            out,
            download_name='Weekly_Attendance.xlsx',
            as_attachment=True,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        
    except Exception as e:
        flash(f"Error generating Excel report: {str(e)}", "danger")
        return redirect(url_for('index'))


# ── INIT ────────────────────────────────────────

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)