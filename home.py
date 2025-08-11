from flask import Blueprint, session, redirect, render_template, flash, request, jsonify
import sqlite3
import google.generativeai as genai
import pdfplumber
import os
import random
from werkzeug.utils import secure_filename
from openai import OpenAI
from contextlib import contextmanager

home_bp = Blueprint('home', __name__)

def get_api_key():
    conn = sqlite3.connect('database.db')  # Adjust path if needed
    c = conn.cursor()
    c.execute("SELECT key FROM api_keys WHERE service_name = ?", ("openai",))
    row = c.fetchone()
    conn.close()
    if row:
        return row[0]
    else:
        raise ValueError("API key not found in database")

# Fetch the API key from the database
api_key = get_api_key()

# Initialize OpenAI client with the key from DB
client = OpenAI(api_key=api_key)

# Database connection context manager
@contextmanager
def get_db_connection():
    conn = None
    try:
        conn = sqlite3.connect('database.db', timeout=30.0)
        conn.execute('PRAGMA journal_mode=WAL')  # Enable WAL mode for better concurrency
        yield conn
    except Exception as e:
        if conn:
            conn.rollback()
        raise e
    finally:
        if conn:
            conn.close()

# integrating open api
@home_bp.route('/generate-questions', methods=['POST'])
def generate_questions():
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        pdf = request.files['pdf']
        num_questions = int(request.form.get('num_questions'))
        course_id = request.form.get('course_id')  # This may be None
        mode = request.form.get('mode', 'class')  # Defaults to 'class'

        if not pdf:
            flash("Please upload a PDF.", "danger")
            return redirect('/study' if mode == 'study' else f'/class/{course_id}')

        filename = secure_filename(pdf.filename)
        pdf_path = os.path.join('uploads', filename)
        os.makedirs('uploads', exist_ok=True)
        pdf.save(pdf_path)

        text = ""
        with pdfplumber.open(pdf_path) as pdf_file:
            for page in pdf_file.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"

        try:
            os.remove(pdf_path)
        except OSError:
            pass

        if not text.strip():
            flash("Could not extract text from PDF.", "danger")
            return redirect('/study' if mode == 'study' else f'/class/{course_id}')

        trimmed_text = text[:3000]

        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "system",
                    "content": "You are a teacher creating multiple-choice questions."
                },
                {
                    "role": "user",
                    "content": (
                        f"Based on the following material, create {num_questions} multiple-choice questions. "
                        "Each question should have exactly 3 options labeled A, B, and C. "
                        "Clearly indicate the correct answer on a new line in the format 'Answer: B'. "
                        "Separate each question with the delimiter: ###\n\n"
                        "--- BEGIN MATERIAL ---\n"
                        f"{trimmed_text}\n"
                        "--- END MATERIAL ---"
                    )
                }
            ]
        )

        questions = response.choices[0].message.content.strip()
        session['generated_questions'] = questions

        return redirect('/study' if mode == 'study' else f'/class/{course_id}')

    except Exception as e:
        flash(f"Error generating questions: {str(e)}", "danger")
        return redirect('/study' if mode == 'study' else f'/class/{course_id}')

# generating questions for study.html
@home_bp.route('/study-questions', methods=['POST'])
def study_questions():
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        pdf = request.files['pdf']
        num_questions = int(request.form.get('num_questions'))

        if not pdf:
            flash("Please upload a PDF.", "danger")
            return redirect('/study')

        # Save uploaded PDF
        filename = secure_filename(pdf.filename)
        pdf_path = os.path.join('uploads', filename)
        os.makedirs('uploads', exist_ok=True)
        pdf.save(pdf_path)

        # Extract text
        text = ""
        with pdfplumber.open(pdf_path) as pdf_file:
            for page in pdf_file.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"

        os.remove(pdf_path)

        if not text.strip():
            flash("Could not extract text from PDF.", "danger")
            return redirect('/study')

        trimmed_text = text[:3000]

        # Generate MCQs with OpenAI
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "You are a teacher creating multiple-choice questions."},
                {"role": "user", "content": (
                    f"Based on the following material, create {num_questions} multiple-choice questions. "
                    "Each question should have exactly 3 options labeled A, B, and C. "
                    "Clearly indicate the correct answer on a new line in the format 'Answer: B'. "
                    "Separate each question with the delimiter: ###\n\n"
                    "--- BEGIN MATERIAL ---\n"
                    f"{trimmed_text}\n"
                    "--- END MATERIAL ---"
                )}
            ]
        )

        questions = response.choices[0].message.content.strip()

        # Fetch user info
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute("SELECT name, email, phone, usertype FROM users WHERE id = ?", (session['user_id'],))
        user_row = c.fetchone()
        conn.close()

        if not user_row:
            flash("User not found.", "danger")
            return redirect('/login')

        user_info = {
            'name': user_row[0],
            'email': user_row[1],
            'phone': user_row[2],
            'usertype': user_row[3]
        }

        # Render study page with generated questions
        return render_template('study.html', user=user_info, questions=questions)

    except Exception as e:
        flash(f"Error generating questions: {str(e)}", "danger")
        return redirect('/study')


# generated test saving to db 
@home_bp.route('/save-questions', methods=['POST'])
def save_questions():
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        # ✅ Grab course_id and validate it
        course_id = request.form.get('course_id')
        if not course_id:
            flash("Course ID is missing from the form submission.", "danger")
            return redirect('/')

        try:
            course_id = int(course_id)
        except ValueError:
            flash("Invalid course ID format.", "danger")
            return redirect('/')

        title = request.form.get('title')
        instructions = request.form.get('instructions', '')

        # Prepare to collect parsed question blocks
        question_blocks = []
        question_prefix = 'q'

        for key in request.form.keys():
            if key.startswith(question_prefix):
                parts = key.split('_')  # e.g., q1_part1
                block_id = int(parts[0][1:])  # 'q1' -> 1
                part_no = int(parts[1].replace("part", ""))

                while len(question_blocks) <= block_id:
                    question_blocks.append({})

                question_blocks[block_id][part_no] = request.form[key]

        # Connect to DB
        with get_db_connection() as conn:
            c = conn.cursor()

            # Insert into tests
            c.execute('''
                INSERT INTO tests (course_id, title, instructions)
                VALUES (?, ?, ?)
            ''', (course_id, title, instructions))
            test_id = c.lastrowid

            # Insert questions
            for block in question_blocks:
                if not block:
                    continue

                question = block.get(1, '').replace("**", "").strip()
                option1 = block.get(2, '').strip()
                option2 = block.get(3, '').strip()
                option3 = block.get(4, '').strip()
                answer_raw = block.get(5, '').upper().strip()

                if "A" in answer_raw:
                    correct_answer = "Option 1"
                elif "B" in answer_raw:
                    correct_answer = "Option 2"
                elif "C" in answer_raw:
                    correct_answer = "Option 3"
                else:
                    correct_answer = "Option 1"  # fallback

                c.execute('''
                    INSERT INTO test_questions (test_id, question, option1, option2, option3, correct_answer)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (test_id, question, option1, option2, option3, correct_answer))

            conn.commit()

        flash("Test and questions saved successfully!", "success")
        return redirect(f'/class/{course_id}')

    except Exception as e:
        flash(f"Error saving questions: {str(e)}", "danger")
        # fallback redirect
        return redirect('/index')  # or some safe page like home

# index
@home_bp.route('/index')
def index():
    if 'user_id' not in session:
        return redirect('/login')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT name, email, phone, usertype FROM users WHERE id = ?", (session['user_id'],))
            user = c.fetchone()

        if user:
            user_info = {
                'name': user[0],
                'email': user[1],
                'phone': user[2],
                'usertype': user[3]
            }
            return render_template('index.html', user=user_info)
        else:
            flash("User not found.", "danger")
            return redirect('/login')

    except Exception as e:
        flash(f"Database error: {str(e)}", "danger")
        return redirect('/login')

# Courses page
@home_bp.route('/courses')
def courses():
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Fetch user info
            c.execute("SELECT name, email, phone, usertype FROM users WHERE id = ?", (session['user_id'],))
            user = c.fetchone()

            if not user:
                flash("User not found.", "danger")
                return redirect('/login')

            user_info = {
                'name': user[0],
                'email': user[1],
                'phone': user[2],
                'usertype': user[3]
            }

            usertype = user_info['usertype']
            user_id_str = str(session['user_id'])

            if usertype == 'lecturer':
                # Lecturer: Show only their created courses
                c.execute("SELECT * FROM courses WHERE admin_id = ?", (session['user_id'],))
                courses = c.fetchall()
            elif usertype == 'user':  # 👈 FIXED: student usertype is 'user'
                # Student: Show only courses they are enrolled in
                c.execute("SELECT * FROM courses WHERE user_ids LIKE ?", (f'%{user_id_str}%',))
                all_courses = c.fetchall()

                # Filter to avoid partial matches like 1 in 11
                courses = []
                for course in all_courses:
                    user_ids = course[5]  # user_ids column
                    if user_ids:
                        id_list = [uid.strip() for uid in user_ids.split(',')]
                        if user_id_str in id_list:
                            courses.append(course)
            else:
                # Other usertypes see nothing (customize as needed)
                courses = []

        return render_template('courses.html', user=user_info, courses=courses)

    except Exception as e:
        flash(f"Database error: {str(e)}", "danger")
        return redirect('/login')

# assignment page
@home_bp.route('/assignments/<int:test_id>', methods=['GET'])
def assignments(test_id):
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Get current user
            c.execute("SELECT id, name, email, phone, usertype FROM users WHERE id = ?", (session['user_id'],))
            user = c.fetchone()
            if not user:
                flash("User not found.", "danger")
                return redirect('/login')

            user_info = {
                'id': user[0],
                'name': user[1],
                'email': user[2],
                'phone': user[3],
                'usertype': user[4]
            }

            # Get test details
            c.execute("SELECT id, title, instructions, date_created FROM tests WHERE id = ?", (test_id,))
            test = c.fetchone()
            if not test:
                flash("Test not found.", "danger")
                return redirect('/')

            # Get test questions
            c.execute('''
                SELECT id, question, option1, option2, option3, correct_answer
                FROM test_questions
                WHERE test_id = ?
            ''', (test_id,))
            questions = c.fetchall()

            score = None
            remark = None
            submissions = []
            unsubmitted_users = []
            student_answers = []
            submitted_answers = {}

            if user_info['usertype'] == 'admin':
                # Admin: Get all submitted students
                c.execute('''
                    SELECT DISTINCT user_id FROM test_submissions WHERE test_id = ?
                ''', (test_id,))
                submitted_user_ids = [row[0] for row in c.fetchall()]

                submitted_users_data = []
                for u_id in submitted_user_ids:
                    c.execute("SELECT name FROM users WHERE id = ?", (u_id,))
                    name_row = c.fetchone()
                    student_name = name_row[0] if name_row else "Unknown"

                    c.execute('''
                        SELECT question_id, selected_answer FROM test_submissions
                        WHERE user_id = ? AND test_id = ?
                    ''', (u_id, test_id))
                    answers = c.fetchall()

                    correct_count = 0
                    for q in questions:
                        question_id = q[0]
                        correct_answer = q[5]
                        user_answer = next((s[1] for s in answers if s[0] == question_id), None)
                        if user_answer == correct_answer:
                            correct_count += 1

                    total_questions = len(questions)
                    submitted_users_data.append({
                        'name': student_name,
                        'score': f"{correct_count}/{total_questions}"
                    })

                c.execute("SELECT id, name FROM users WHERE usertype = 'student'")
                all_students = c.fetchall()
                unsubmitted_users = [s for s in all_students if s[0] not in submitted_user_ids]

                submissions = submitted_users_data

            else:
                # Student: get their answers
                c.execute('''
                    SELECT question_id, selected_answer
                    FROM test_submissions
                    WHERE user_id = ? AND test_id = ?
                ''', (user_info['id'], test_id))
                user_submissions = c.fetchall()

                if user_submissions:
                    correct_count = 0

                    for q in questions:
                        question_id = q[0]
                        question_text = q[1]
                        options = [q[2], q[3], q[4]]
                        correct_answer = q[5]

                        user_answer = next((s[1] for s in user_submissions if s[0] == question_id), None)
                        if user_answer:
                            submitted_answers[question_id] = user_answer

                        is_correct = (user_answer == correct_answer)
                        if is_correct:
                            correct_count += 1

                        student_answers.append({
                            'question': question_text,
                            'options': options,
                            'selected_answer': user_answer,
                            'correct_answer': correct_answer,
                            'is_correct': is_correct
                        })

                    total_questions = len(questions)
                    score = f"{correct_count}/{total_questions}"
                    percent = correct_count / total_questions if total_questions > 0 else 0

                    if percent == 1:
                        remark = "🌟 Excellent!"
                    elif percent >= 0.8:
                        remark = "👍 Wonderful!"
                    elif percent >= 0.5:
                        remark = "🙂 Good Job!"
                    else:
                        remark = "🔍 Keep Practicing!"

                    submissions = True

        return render_template(
            'assignments.html',
            user=user_info,
            test=test,
            questions=questions,
            has_submitted=submissions if user_info['usertype'] != 'admin' else False,
            score=score,
            remark=remark,
            all_submissions=submissions if user_info['usertype'] == 'admin' else [],
            unsubmitted_users=unsubmitted_users,
            student_answers=student_answers if user_info['usertype'] != 'admin' else [],
            submitted_answers=submitted_answers  # ✅ Pass to template
        )

    except Exception as e:
        flash(f"Database error: {str(e)}", "danger")
        return redirect('/')

# Results page
@home_bp.route('/results')
def results():
    if 'user_id' not in session:
        return redirect('/login')

    try:
        user_id = str(session['user_id'])  # convert to string to match how it's stored in course user_ids
        with get_db_connection() as conn:
            c = conn.cursor()

            # Get user info
            c.execute("SELECT name, email, phone, usertype FROM users WHERE id = ?", (user_id,))
            user = c.fetchone()

            if not user:
                flash("User not found.", "danger")
                return redirect('/login')

            user_info = {
                'name': user[0],
                'email': user[1],
                'phone': user[2],
                'usertype': user[3]
            }

            # Get all courses where user_id is in user_ids string
            c.execute("SELECT id FROM courses")
            all_course_ids = [row[0] for row in c.fetchall()]

            valid_course_ids = []
            for course_id in all_course_ids:
                c.execute("SELECT user_ids FROM courses WHERE id = ?", (course_id,))
                row = c.fetchone()
                if row and row[0]:
                    course_user_ids = row[0].split(',')
                    if user_id in course_user_ids:
                        valid_course_ids.append(course_id)

            if not valid_course_ids:
                tests = []
            else:
                placeholders = ','.join('?' * len(valid_course_ids))
                c.execute(f'''
                    SELECT tests.id, tests.title, tests.date_created, courses.course_name
                    FROM tests
                    JOIN courses ON tests.course_id = courses.id
                    WHERE tests.course_id IN ({placeholders})
                    ORDER BY tests.date_created DESC
                ''', valid_course_ids)
                tests = c.fetchall()

            return render_template('results.html', user=user_info, tests=tests)

    except Exception as e:
        flash(f"Database error: {str(e)}", "danger")
        return redirect('/login')

# Study page
@home_bp.route('/study')
def study():
    if 'user_id' not in session:
        return redirect('/login')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Get user info
            c.execute("SELECT name, email, phone, usertype FROM users WHERE id = ?", (session['user_id'],))
            user = c.fetchone()

            if not user:
                flash("User not found.", "danger")
                return redirect('/login')

            user_info = {
                'name': user[0],
                'email': user[1],
                'phone': user[2],
                'usertype': user[3]
            }

            # Get quiz history
            c.execute("""
                SELECT question, correct_letter, correct_option, selected_letter, selected_option, is_correct, date_taken
                FROM quiz_results
                WHERE user_id = ?
                ORDER BY date_taken DESC
            """, (session['user_id'],))
            quiz_history = c.fetchall()

            return render_template('study.html', user=user_info, quiz_history=quiz_history)

    except Exception as e:
        flash(f"Database error: {str(e)}", "danger")
        return redirect('/login')

# for users
@home_bp.route('/users')
def users():
    if 'user_id' not in session:
        flash("You must be logged in to access this page.", "danger")
        return redirect('/login')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT name, email, phone, usertype FROM users WHERE id = ?", (session['user_id'],))
            user = c.fetchone()

            if not user or user[3] != 'admin':
                flash("Access denied. Admins only.", "danger")
                return redirect('/login')

            # Get current admin user info
            user_info = {
                'name': user[0],
                'email': user[1],
                'phone': user[2],
                'usertype': user[3]
            }

            # Fetch all users from DB
            c.execute("SELECT name, email, phone, usertype FROM users")
            all_users = c.fetchall()

        return render_template('users.html', user=user_info, users=all_users)

    except Exception as e:
        flash(f"Database error: {str(e)}", "danger")
        return redirect('/login')

# to update usertype
@home_bp.route('/update-usertype', methods=['POST'])
def update_usertype():
    if 'user_id' not in session:
        flash("Unauthorized access.", "danger")
        return redirect('/users')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Confirm that the current user is an admin
            c.execute("SELECT usertype FROM users WHERE id = ?", (session['user_id'],))
            current_user = c.fetchone()
            if not current_user or current_user[0] != 'admin':
                flash("Access denied. Only admins can perform this action.", "danger")
                return redirect('/users')

            email = request.form.get('email')
            new_usertype = request.form.get('usertype')

            # Ensure the target user exists
            c.execute("SELECT id FROM users WHERE email = ?", (email,))
            target_user = c.fetchone()
            if not target_user:
                flash("User with this email not found.", "danger")
            else:
                c.execute("UPDATE users SET usertype = ? WHERE email = ?", (new_usertype, email))
                conn.commit()
                flash("Usertype updated successfully.", "success")

    except Exception as e:
        flash(f"Error updating usertype: {str(e)}", "danger")

    return redirect('/users')

# to create a course
@home_bp.route('/create-course', methods=['POST'])
def create_course():
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        course_name = request.form.get('course_name')
        if not course_name:
            flash("Course name is required.", "danger")
            return redirect('/index')

        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT name FROM users WHERE id = ?", (session['user_id'],))
            admin = c.fetchone()

            if not admin:
                flash("Admin not found.", "danger")
                return redirect('/index')

            from datetime import datetime
            date_created = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
            
            c.execute("""
                INSERT INTO courses (course_name, admin_name, admin_id, user_names, user_ids, date_created)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (course_name, admin[0], session['user_id'], '', '', date_created))

            conn.commit()

        flash("Course created successfully!", "success")
        return redirect('/courses')

    except Exception as e:
        flash(f"Error creating course: {str(e)}", "danger")
        return redirect('/index')

# class
@home_bp.route('/class/<int:course_id>')
def view_class(course_id):
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Get course details
            c.execute("SELECT * FROM courses WHERE id = ?", (course_id,))
            course = c.fetchone()
            if not course:
                flash("Course not found.", "danger")
                return redirect('/courses')

            # Get current user info
            c.execute("SELECT id, name, email, phone, usertype FROM users WHERE id = ?", (session['user_id'],))
            user = c.fetchone()
            if not user:
                flash("User not found.", "danger")
                return redirect('/login')

            user_info = {
                'id': user[0],
                'name': user[1],
                'email': user[2],
                'phone': user[3],
                'usertype': user[4]
            }

            # Get only student users (usertype 'user'), excluding current user
            c.execute("""
                SELECT id, email, name FROM users
                WHERE usertype = 'user' AND id != ?
            """, (user_info['id'],))
            all_users = c.fetchall()

            # Get messages for this course
            c.execute('''
                SELECT messages.message, messages.date, users.name
                FROM messages
                JOIN users ON messages.user_id = users.id
                WHERE messages.group_id = ?
                ORDER BY messages.date ASC
            ''', (course_id,))
            messages = c.fetchall()

            # Get all tests for this course
            c.execute('''
                SELECT id, title, instructions, date_created
                FROM tests
                WHERE course_id = ?
                ORDER BY date_created DESC
            ''', (course_id,))
            tests = c.fetchall()

            test_data = []
            for test in tests:
                test_id = test[0]
                test_title = test[1]
                test_instructions = test[2]
                test_date = test[3]

                c.execute('''
                    SELECT question, option1, option2, option3, correct_answer
                    FROM test_questions
                    WHERE test_id = ?
                ''', (test_id,))
                questions = c.fetchall()

                test_data.append({
                    'id': test_id,
                    'title': test_title,
                    'instructions': test_instructions,
                    'date_created': test_date,
                    'questions': questions
                })

        # Get any generated questions from session
        generated_questions = session.pop('generated_questions', None)

        return render_template(
            'class.html',
            user=user_info,
            course=course,
            course_id=course_id,
            all_users=all_users,
            messages=messages,
            tests=test_data,
            questions=generated_questions
        )

    except Exception as e:
        flash(f"Database error: {str(e)}", "danger")
        return redirect('/courses')

# to add users 
@home_bp.route('/add-users-to-course', methods=['POST'])
def add_users_to_course():
    if 'user_id' not in session:
        flash("Unauthorized access.", "danger")
        return redirect('/login')

    try:
        course_id = request.form.get('course_id')
        selected_emails = request.form.getlist('user_emails')

        if not selected_emails:
            flash("No users selected.", "warning")
            return redirect(f'/class/{course_id}')

        with get_db_connection() as conn:
            c = conn.cursor()

            # Fetch current user_ids and user_names for this course
            c.execute("SELECT user_ids, user_names FROM courses WHERE id = ?", (course_id,))
            existing = c.fetchone()
            existing_ids = existing[0].split(',') if existing[0] else []
            existing_names = existing[1].split(',') if existing[1] else []

            # Fetch new selected users
            placeholders = ','.join(['?'] * len(selected_emails))
            c.execute(f"SELECT id, name FROM users WHERE email IN ({placeholders})", selected_emails)
            results = c.fetchall()

            # Append new users, avoiding duplicates
            for user_id, user_name in results:
                if str(user_id) not in existing_ids:
                    existing_ids.append(str(user_id))
                    existing_names.append(user_name)

            # Convert back to comma-separated string
            updated_ids = ','.join(existing_ids)
            updated_names = ','.join(existing_names)

            # Update the course
            c.execute("""
                UPDATE courses
                SET user_ids = ?, user_names = ?
                WHERE id = ?
            """, (updated_ids, updated_names, course_id))

            conn.commit()

        flash("Users successfully added to the course.", "success")
        return redirect(f'/class/{course_id}')

    except Exception as e:
        flash(f"Error adding users: {str(e)}", "danger")
        return redirect(f'/class/{course_id}')

# to remove users from a classroom
@home_bp.route('/remove-user-from-course', methods=['POST'])
def remove_user_from_course():
    if 'user_id' not in session:
        flash("Unauthorized access.", "danger")
        return redirect('/login')

    try:
        course_id = request.form.get('course_id')
        user_name = request.form.get('user_name')

        with get_db_connection() as conn:
            c = conn.cursor()

            # Get current user_ids and user_names for the course
            c.execute("SELECT user_names, user_ids FROM courses WHERE id = ?", (course_id,))
            course = c.fetchone()

            if not course:
                flash("Course not found.", "danger")
                return redirect('/courses')

            current_names = [n.strip() for n in course[0].split(',') if n.strip()]
            current_ids = [uid.strip() for uid in course[1].split(',') if uid.strip()]

            # Remove the user_name
            if user_name in current_names:
                index = current_names.index(user_name)
                current_names.pop(index)
                current_ids.pop(index)

                new_names = ','.join(current_names)
                new_ids = ','.join(current_ids)

                c.execute("""
                    UPDATE courses
                    SET user_names = ?, user_ids = ?
                    WHERE id = ?
                """, (new_names, new_ids, course_id))

                conn.commit()
                flash("User removed from course.", "success")
            else:
                flash("User not found in course.", "warning")

        return redirect(f'/class/{course_id}')

    except Exception as e:
        flash(f"Error removing user: {str(e)}", "danger")
        return redirect(f'/class/{course_id}')

# to send messages for admin
@home_bp.route('/send-message', methods=['POST'])
def send_message():
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        course_id = request.form.get('course_id')
        message_text = request.form.get('message')

        if not message_text.strip():
            flash("Message cannot be empty.", "warning")
            return redirect(f'/class/{course_id}')

        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute("INSERT INTO messages (group_id, user_id, message) VALUES (?, ?, ?)", 
                      (course_id, session['user_id'], message_text))
            conn.commit()

        flash("Message sent!", "success")
        return redirect(f'/class/{course_id}')

    except Exception as e:
        flash(f"Error sending message: {str(e)}", "danger")
        return redirect(f'/class/{course_id}')

# to add an assesment
@home_bp.route('/add-test', methods=['POST'])
def add_test():
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        course_id = request.form.get('course_id')
        title = request.form.get('title')
        instructions = request.form.get('instructions', '')

        questions = request.form.getlist('question[]')
        option1s = request.form.getlist('option1[]')
        option2s = request.form.getlist('option2[]')
        option3s = request.form.getlist('option3[]')
        corrects = request.form.getlist('correct_answer[]')

        with get_db_connection() as conn:
            c = conn.cursor()

            # Insert the test
            c.execute('''
                INSERT INTO tests (course_id, title, instructions)
                VALUES (?, ?, ?)
            ''', (course_id, title, instructions))
            test_id = c.lastrowid  # get the new test ID

            # Insert its questions
            for i in range(len(questions)):
                c.execute('''
                    INSERT INTO test_questions (test_id, question, option1, option2, option3, correct_answer)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (
                    test_id,
                    questions[i],
                    option1s[i],
                    option2s[i],
                    option3s[i],
                    corrects[i]
                ))

            conn.commit()

        flash("Test created successfully!", "success")
        return redirect(f'/class/{course_id}')

    except Exception as e:
        flash(f"Error creating test: {str(e)}", "danger")
        return redirect(f'/class/{course_id}') 


# to delete test
@home_bp.route('/delete-test', methods=['POST'])
def delete_test():
    if 'user_id' not in session:
        flash("Unauthorized.", "danger")
        return redirect('/login')

    conn = sqlite3.connect('database.db')
    c = conn.cursor()

    test_id = request.form.get('test_id')

    # Optional: Check if current user is admin
    c.execute("SELECT usertype FROM users WHERE id = ?", (session['user_id'],))
    usertype = c.fetchone()
    if not usertype or usertype[0] != 'admin':
        conn.close()
        flash("Access denied.", "danger")
        return redirect('/')

    # Delete test questions first (foreign key constraint)
    c.execute("DELETE FROM test_questions WHERE test_id = ?", (test_id,))
    # Then delete the test
    c.execute("DELETE FROM tests WHERE id = ?", (test_id,))

    conn.commit()
    conn.close()

    flash("Test deleted successfully.", "success")
    return redirect(request.referrer or '/')

# Submit Assignment (Test Answers)
@home_bp.route('/submit-assignment/<int:test_id>', methods=['POST'])
def submit_assignment(test_id):
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    user_id = session['user_id']

    conn = sqlite3.connect('database.db')
    c = conn.cursor()

    # Get all questions for this test (to know how many to expect)
    c.execute("SELECT id FROM test_questions WHERE test_id = ?", (test_id,))
    questions = c.fetchall()

    if not questions:
        conn.close()
        flash("No questions found for this test.", "danger")
        return redirect(f'/assignments/{test_id}')

    for index, question in enumerate(questions, start=1):
        question_id = question[0]
        answer_key = f'q{index}'
        selected_answer = request.form.get(answer_key)

        if selected_answer:
            c.execute('''
                INSERT INTO test_submissions (user_id, test_id, question_id, selected_answer)
                VALUES (?, ?, ?, ?)
            ''', (user_id, test_id, question_id, selected_answer))

    conn.commit()
    conn.close()

    flash("Your answers have been submitted successfully.", "success")
    return redirect(f'/assignments/{test_id}')  # Or wherever you want to send them next

# to delete course
@home_bp.route('/delete-class/<int:course_id>', methods=['POST'])
def delete_class(course_id):
    if 'user_id' not in session:
        flash("You must be logged in.", "danger")
        return redirect('/login')

    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Optional: check if current user is allowed to delete
            c.execute("SELECT admin_id FROM courses WHERE id = ?", (course_id,))
            course = c.fetchone()

            if not course:
                flash("Course not found.", "warning")
                return redirect('/courses')

            if course[0] != session['user_id']:
                flash("You are not authorized to delete this course.", "danger")
                return redirect('/courses')

            # Delete course
            c.execute("DELETE FROM courses WHERE id = ?", (course_id,))
            conn.commit()

        flash("Class deleted successfully.", "success")
        return redirect('/courses')

    except Exception as e:
        flash(f"Error deleting class: {str(e)}", "danger")
        return redirect('/courses')

# to save the quiz from study.html
@home_bp.route('/submit-quiz', methods=['POST'])
def submit_quiz():
    data = request.get_json()
    user_id = session.get('user_id')
    answers = data.get('answers', [])

    if not user_id or not answers:
        return jsonify({"error": "Missing required fields"}), 400

    conn = sqlite3.connect('database.db')
    c = conn.cursor()

    for answer in answers:
        c.execute('''
            INSERT INTO quiz_results (
                user_id,
                question,
                correct_letter,
                correct_option,
                selected_letter,
                selected_option,
                is_correct
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            user_id,
            answer['question_text'],
            answer['correct_letter'],
            answer['correct_option'],
            answer.get('selected_letter'),
            answer.get('selected_option'),
            1 if answer['is_correct'] else 0
        ))

    conn.commit()
    conn.close()
    return jsonify({"message": "Quiz results saved!"}), 200
