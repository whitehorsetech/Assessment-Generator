from flask import Flask, render_template, request, redirect, session, flash
from flask_mail import Mail, Message
import random
import sqlite3
from database import init_db

# ⬇️ Import blueprint from home.py
from home import home_bp

app = Flask(__name__)
app.secret_key = 'your_secret_key'  # Replace with a strong secret

# Configure Flask-Mail
app.config["MAIL_SERVER"] = "smtp.gmail.com"
app.config["MAIL_PORT"] = 587
app.config["MAIL_USE_TLS"] = True
app.config["MAIL_USERNAME"] = "ikechukwungene21@gmail.com"
app.config["MAIL_PASSWORD"] = "eckeefwazpcofksw"
app.config["MAIL_DEFAULT_SENDER"] = "ikechukwungene21@gmail.com"

mail = Mail(app)

# Initialize DB
init_db()

# ⬇️ Register the blueprint here
app.register_blueprint(home_bp)


@app.route('/')
def home():
    return redirect('/register')

# for create account
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        phone = request.form['phone']
        password = request.form['password']

        # Check if email or phone already exists
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE email = ? OR phone = ?", (email, phone))
        existing = c.fetchone()
        conn.close()

        if existing:
            flash("Email or phone number already exists!", "danger")
            return redirect('/register')

        # Save to session
        otp = str(random.randint(100000, 999999))
        session['user_data'] = {
            'name': name,
            'email': email,
            'phone': phone,
            'password': password
        }
        session['otp'] = otp

        # Send OTP
        try:
            msg = Message("Your Verification OTP", recipients=[email])
            msg.body = f"Your OTP is: {otp}"
            mail.send(msg)
            flash("OTP sent to your email.", "success")
            return redirect('/verify')
        except Exception as e:
            print(e)
            flash("Failed to send OTP. Try again.", "danger")
            return redirect('/register')

    return render_template('register.html')

# for verify otp
@app.route('/verify', methods=['GET', 'POST'])
def verify():
    if 'user_data' not in session:
        return redirect('/register')

    if request.method == 'POST':
        entered_otp = request.form['otp']
        if entered_otp == session.get('otp'):
            # Save user to DB
            data = session['user_data']
            conn = sqlite3.connect('database.db')
            c = conn.cursor()
            c.execute("INSERT INTO users (name, email, phone, password) VALUES (?, ?, ?, ?)",
                      (data['name'], data['email'], data['phone'], data['password']))
            conn.commit()
            conn.close()

            # Store name in session and go to index
            session['name'] = data['name']
            flash("Email verified. Account created!", "success")

            # Clean up
            session.pop('user_data', None)
            session.pop('otp', None)

            return redirect('/index')
        else:
            flash("Incorrect OTP", "danger")
            return redirect('/verify')

    return render_template('verifyemail.html')

# for login
@app.route('/login', methods=['GET', 'POST'])
def login():
    session.clear()  # Clear old session data

    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']

        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute("SELECT id, name FROM users WHERE email = ? AND password = ?", (email, password))
        user = c.fetchone()
        conn.close()

        if user:
            session['user_id'] = user[0]
            session['name'] = user[1]
            flash("Login successful!", "success")
            return redirect('/index')
        else:
            flash("Invalid credentials", "danger")
            return render_template('login.html', email=email)  # ⬅️ send email back to template

    return render_template('login.html', email="")  # ⬅️ default if GET request

# for logout
@app.route('/logout')
def logout():
    session.clear()
    flash("Logged out successfully.", "info")
    return redirect('/login')

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form['email']
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute("SELECT name FROM users WHERE email = ?", (email,))
        user = c.fetchone()
        conn.close()

        if not user:
            flash("No account with this email.", "danger")
            return redirect('/forgot-password')

        otp = str(random.randint(100000, 999999))
        session['reset_email'] = email
        session['reset_name'] = user[0]
        session['reset_otp'] = otp

        try:
            msg = Message("Password Reset OTP", recipients=[email])
            msg.body = f"Your OTP to reset your password is: {otp}"
            mail.send(msg)
            flash("OTP sent to your email.", "success")
            return redirect('/confirm-reset')
        except Exception as e:
            print(e)
            flash("Failed to send OTP.", "danger")
            return redirect('/forgot-password')

    return render_template('reset.html')

@app.route('/confirm-reset', methods=['GET', 'POST'])
def confirm_reset():
    if 'reset_email' not in session:
        flash("Session expired. Please start again.", "warning")
        return redirect('/forgot-password')

    if request.method == 'POST':
        entered_otp = request.form['otp']
        if entered_otp == session.get('reset_otp'):
            flash("OTP verified. You can now reset your password.", "success")
            return redirect('/password-reset')
        else:
            flash("Invalid OTP. Try again.", "danger")
            return redirect('/confirm-reset')

    return render_template('confirmreset.html')


@app.route('/password-reset', methods=['GET', 'POST'])
def password_reset():
    if 'reset_email' not in session:
        flash("Session expired. Please start again.", "warning")
        return redirect('/forgot-password')

    if request.method == 'POST':
        new_password = request.form['new_password']
        email = session['reset_email']

        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute("UPDATE users SET password = ? WHERE email = ?", (new_password, email))
        conn.commit()
        conn.close()

        # Clear reset session data
        session.pop('reset_email', None)
        session.pop('reset_name', None)
        session.pop('reset_otp', None)

        flash("Password reset successful. Please log in.", "success")
        return redirect('/login')

    return render_template('passwordreset.html')


if __name__ == '__main__':
    app.run(debug=True)
