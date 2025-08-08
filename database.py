import sqlite3

def init_db():
    # Connect to (or create) the SQLite database
    conn = sqlite3.connect('database.db')

    # Create a cursor to execute SQL
    c = conn.cursor()

    # Create the users table
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            phone TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            usertype TEXT DEFAULT 'user'
        )
    ''')

     # Create the courses table
    c.execute('''
        CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_name TEXT NOT NULL,
            admin_name TEXT NOT NULL,
            admin_id INTEGER NOT NULL,
            user_names TEXT,
            user_ids TEXT,
            date_created TEXT DEFAULT (datetime('now'))
        )
    ''')

      # ✅ Create the messages table
    c.execute('''
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            date TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (group_id) REFERENCES courses(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    ''')

     # ✅ New: tests table
    c.execute('''
        CREATE TABLE IF NOT EXISTS tests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            instructions TEXT,
            date_created TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (course_id) REFERENCES courses(id)
        )
    ''')

     # ✅ New: test_questions table
    c.execute('''
        CREATE TABLE IF NOT EXISTS test_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            test_id INTEGER NOT NULL,
            question TEXT NOT NULL,
            option1 TEXT NOT NULL,
            option2 TEXT NOT NULL,
            option3 TEXT NOT NULL,
            correct_answer TEXT NOT NULL,
            FOREIGN KEY (test_id) REFERENCES tests(id)
        )
    ''')

    # ✅ New: submisson table
    c.execute('''
        CREATE TABLE IF NOT EXISTS test_submissions (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             user_id INTEGER NOT NULL,
             test_id INTEGER NOT NULL,
             question_id INTEGER NOT NULL,
             selected_answer TEXT NOT NULL,
             submitted_at TEXT DEFAULT (datetime('now')),
             FOREIGN KEY (user_id) REFERENCES users(id),
             FOREIGN KEY (test_id) REFERENCES tests(id),
             FOREIGN KEY (question_id) REFERENCES test_questions(id)
        )
    ''')

        # ✅ New: quiz_results table
    c.execute('''
        CREATE TABLE IF NOT EXISTS quiz_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            question TEXT NOT NULL,
            correct_letter TEXT NOT NULL,
            correct_option TEXT NOT NULL,
            selected_letter TEXT,
            selected_option TEXT,
            is_correct BOOLEAN,
            date_taken DATETIME DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    ''')




    # Save changes and close connection
    conn.commit()
    conn.close()

    print("Database and users table created successfully.")
