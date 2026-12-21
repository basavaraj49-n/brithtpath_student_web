"""SQLite connection helpers, schema, and first-run seed data."""
import sqlite3
from pathlib import Path
from flask import current_app, g
from academic_migration import migrate_academic
from academic_v2 import migrate_hierarchy


def get_db():
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(db_path)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'student' CHECK(role IN ('student', 'admin')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS subjects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        slug TEXT NOT NULL UNIQUE,
        description TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS topics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        slug TEXT NOT NULL,
        description TEXT NOT NULL,
        guidance TEXT NOT NULL,
        UNIQUE(subject_id, slug)
    );
    CREATE TABLE IF NOT EXISTS questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
        topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        question_text TEXT NOT NULL,
        option_a TEXT NOT NULL,
        option_b TEXT NOT NULL,
        option_c TEXT NOT NULL,
        option_d TEXT NOT NULL,
        correct_answer TEXT NOT NULL CHECK(correct_answer IN ('a','b','c','d')),
        difficulty TEXT NOT NULL CHECK(difficulty IN ('Beginner','Intermediate','Advanced')),
        explanation TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS quiz_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        subject_id INTEGER NOT NULL REFERENCES subjects(id),
        topic_id INTEGER NOT NULL REFERENCES topics(id),
        total_questions INTEGER NOT NULL,
        correct_count INTEGER NOT NULL,
        percentage REAL NOT NULL,
        submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS student_answers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        attempt_id INTEGER NOT NULL REFERENCES quiz_attempts(id) ON DELETE CASCADE,
        question_id INTEGER NOT NULL REFERENCES questions(id),
        selected_answer TEXT NOT NULL CHECK(selected_answer IN ('a','b','c','d')),
        is_correct INTEGER NOT NULL CHECK(is_correct IN (0,1)),
        UNIQUE(attempt_id, question_id)
    );
    CREATE TABLE IF NOT EXISTS quiz_submission_tokens (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        used_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS password_reset_tokens (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        used_at INTEGER
    );
    CREATE INDEX IF NOT EXISTS idx_password_reset_user ON password_reset_tokens(user_id,expires_at);
    CREATE TABLE IF NOT EXISTS contact_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL,
        subject TEXT NOT NULL,
        message TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','read','closed')),
        submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_attempt_user_topic ON quiz_attempts(user_id, topic_id, submitted_at);
    """)
    reset_columns={row[1] for row in db.execute("PRAGMA table_info(password_reset_tokens)")}
    if "created_at" not in reset_columns:
        db.execute("ALTER TABLE password_reset_tokens ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0")
        db.execute("UPDATE password_reset_tokens SET created_at=CAST(strftime('%s','now') AS INTEGER) WHERE created_at=0")
    db.commit()
    seed_data(db)
    migrate_academic(db)
    migrate_hierarchy(db)


def seed_data(db):
    """Seed consistent subjects, topics, and original beginner questions once."""
    subject_data = [
        ("Python Programming", "python", "Build confidence with core Python concepts."),
        ("Mathematics", "mathematics", "Practise essential mathematical thinking."),
        ("Computer Science", "computer-science", "Explore the foundations behind modern computing."),
    ]
    db.executemany("INSERT OR IGNORE INTO subjects(name,slug,description) VALUES(?,?,?)", subject_data)
    db.commit()
    subject_ids = {row["slug"]: row["id"] for row in db.execute("SELECT id,slug FROM subjects")}
    topic_data = {
        "python": [
            ("Variables", "variables", "Store and use values in a Python program.", "Choose clear names|Identify basic data types|Use assignment correctly|Trace how values change"),
            ("Loops", "loops", "Repeat actions with for and while loops.", "Practise for loops|Practise while loops|Trace loop conditions|Understand break and continue"),
            ("Functions", "functions", "Organize reusable code with functions.", "Define functions with def|Pass arguments|Return values|Understand local scope"),
            ("Object-Oriented Programming", "object-oriented-programming", "Model data and behaviour with classes and objects.", "Recognize classes and objects|Practise constructors|Use instance attributes|Understand inheritance basics"),
        ],
        "mathematics": [
            ("Algebra", "algebra", "Work with expressions, equations, and unknowns.", "Simplify expressions|Solve one-step equations|Check solutions|Practise signs and brackets"),
            ("Fractions", "fractions", "Compare, simplify, and calculate with fractions.", "Find common denominators|Simplify fractions|Practise multiplication|Convert mixed numbers"),
            ("Geometry", "geometry", "Explore shapes, angles, and measurement.", "Review angle types|Use perimeter formulas|Calculate area|Label units carefully"),
            ("Statistics", "statistics", "Summarize and interpret simple datasets.", "Find mean and median|Identify mode|Read charts carefully|Compare ranges"),
        ],
        "computer-science": [
            ("DBMS", "dbms", "Learn how structured data is stored and queried.", "Review tables and records|Identify primary keys|Understand relationships|Practise simple SQL concepts"),
            ("Computer Networks", "computer-networks", "Understand devices and communication across networks.", "Review network types|Learn common protocols|Trace data packets|Compare wired and wireless"),
            ("Data Structures", "data-structures", "Choose ways to organize and access information.", "Compare arrays and lists|Practise stack operations|Practise queue operations|Trace search steps"),
            ("Operating Systems", "operating-systems", "Explore how operating systems manage computer resources.", "Review process basics|Understand memory management|Compare scheduling ideas|Learn file system roles"),
        ],
    }
    for subject_slug, topics in topic_data.items():
        for name, slug, description, guidance in topics:
            db.execute("INSERT OR IGNORE INTO topics(subject_id,name,slug,description,guidance) VALUES(?,?,?,?,?)",
                       (subject_ids[subject_slug], name, slug, description, guidance))
    db.commit()
    topics = {(row["name"]): row for row in db.execute("SELECT id,subject_id,name FROM topics")}
    bank = _question_bank()
    for topic_name, items in bank.items():
        topic = topics[topic_name]
        for item in items:
            exists = db.execute("SELECT 1 FROM questions WHERE topic_id=? AND question_text=?", (topic["id"], item[0])).fetchone()
            if not exists:
                db.execute("""INSERT INTO questions(subject_id,topic_id,question_text,option_a,option_b,option_c,option_d,correct_answer,difficulty,explanation)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""", (topic["subject_id"], topic["id"], *item))
    db.commit()


def _question_bank():
    """Original questions: five per topic, including every Python topic."""
    return {
        "Variables": [
            ("Which line assigns the integer 7 to a variable named count?", "count = 7", "7 = count", "count == 7", "int count = 7", "a", "Beginner", "The assignment operator stores the value on its right in the name on its left."),
            ("What is the type of the value 3.5?", "int", "float", "str", "bool", "b", "Beginner", "A number with a decimal point is a float in Python."),
            ("Which name is valid for a Python variable?", "first-name", "2nd_place", "student_score", "class", "c", "Beginner", "Names may use underscores but cannot begin with a digit or be a keyword."),
            ("After score = 4 followed by score = score + 3, what is score?", "4", "7", "43", "An error", "b", "Beginner", "The right side is evaluated first, so 4 + 3 is assigned back to score."),
            ("Which value is a Boolean?", "'False'", "0.0", "False", "None of these", "c", "Beginner", "False without quotation marks is a Boolean value; the quoted version is text."),
        ],
        "Loops": [
            ("How many times does for i in range(4) run its body?", "3", "4", "5", "It never runs", "b", "Beginner", "range(4) produces 0, 1, 2, and 3: four values."),
            ("Which loop is often suitable when repetition depends on a condition?", "while", "class", "return", "import", "a", "Beginner", "A while loop repeats as long as its condition is true."),
            ("What does break do inside a loop?", "Skips only the current iteration", "Ends the nearest loop", "Restarts the program", "Pauses for input", "b", "Beginner", "break exits the nearest enclosing loop."),
            ("What does continue do in a loop?", "Ends the whole program", "Skips to the next iteration", "Repeats the previous iteration", "Changes the loop condition", "b", "Beginner", "continue skips the remaining statements in the current iteration."),
            ("What values are produced by range(2, 5)?", "2, 3, 4", "2, 3, 4, 5", "1, 2, 3, 4", "3, 4, 5", "a", "Beginner", "The stop value 5 is excluded, while the start value 2 is included."),
        ],
        "Functions": [
            ("Which keyword starts a function definition in Python?", "func", "function", "def", "make", "c", "Beginner", "Python function definitions begin with the def keyword."),
            ("What does return send back to a caller?", "A value from the function", "The next line number", "A printed message only", "A new variable globally", "a", "Beginner", "return ends a function call and can provide a result value."),
            ("In def greet(name):, what is name?", "A module", "A parameter", "A return value", "A loop", "b", "Beginner", "name is a parameter that receives an argument when the function is called."),
            ("What happens if a function reaches its end without return?", "It returns None", "It repeats forever", "It returns False", "It raises a syntax error", "a", "Beginner", "Python functions return None by default when no return value is given."),
            ("How do you call a function named add?", "call add", "add[]", "add()", "def add", "c", "Beginner", "Parentheses call a function; arguments can be placed inside them."),
        ],
        "Object-Oriented Programming": [
            ("What is a class commonly used to define?", "A blueprint for objects", "A loop condition", "A database file", "A comment", "a", "Beginner", "A class describes data and behaviour that its objects can have."),
            ("What is an instance?", "A specific object created from a class", "A Python keyword", "A type of loop", "A function comment", "a", "Beginner", "An instance is an individual object made from a class."),
            ("Which method commonly initializes a new object's attributes?", "__start__", "__init__", "__main__", "__newfile__", "b", "Beginner", "The __init__ method is called to initialize a newly created instance."),
            ("By convention, what does self refer to in an instance method?", "The current instance", "The parent module", "A new class", "The return type", "a", "Beginner", "self lets an instance method access the current object's attributes and methods."),
            ("What is inheritance used for?", "Reusing or extending another class's behaviour", "Repeating a loop", "Encrypting a password", "Sorting a list automatically", "a", "Beginner", "A subclass can reuse and extend features from a parent class."),
        ],
        "Algebra": [
            ("Solve x + 3 = 8.", "x = 3", "x = 5", "x = 8", "x = 11", "b", "Beginner", "Subtract 3 from both sides to get x = 5."),
            ("Simplify 2a + 3a.", "5a", "5a²", "6a", "a", "a", "Beginner", "Like terms combine by adding their coefficients: 2 + 3 = 5."),
            ("If y = 4, what is 2y + 1?", "7", "8", "9", "10", "c", "Beginner", "Substitute 4 for y: 2 × 4 + 1 = 9."),
            ("Solve 3x = 12.", "x = 3", "x = 4", "x = 9", "x = 15", "b", "Beginner", "Divide both sides by 3 to get x = 4."),
            ("Which expression means 'five less than n'?", "5 - n", "n + 5", "n - 5", "5n", "c", "Beginner", "Five less than n means subtract 5 from n."),
        ],
        "Fractions": [
            ("Which fraction is equivalent to 1/2?", "2/3", "3/6", "2/5", "4/6", "b", "Beginner", "Multiplying numerator and denominator of 1/2 by 3 gives 3/6."),
            ("What is 1/4 + 1/4?", "1/8", "1/2", "2/8", "1", "b", "Beginner", "The denominators match, so add numerators: 2/4, which simplifies to 1/2."),
            ("Simplify 6/8.", "2/3", "3/4", "4/6", "1/4", "b", "Beginner", "Divide the numerator and denominator by their common factor 2."),
            ("What is 1/3 of 12?", "3", "4", "6", "9", "b", "Beginner", "One third of 12 is 12 divided by 3, which is 4."),
            ("Which is greater?", "2/5", "1/2", "They are equal", "Cannot compare", "b", "Beginner", "2/5 is 0.4 while 1/2 is 0.5."),
        ],
        "Geometry": [
            ("How many degrees are in a right angle?", "45", "90", "180", "360", "b", "Beginner", "A right angle measures 90 degrees."),
            ("What is the perimeter of a square with side 3 cm?", "6 cm", "9 cm", "12 cm", "15 cm", "c", "Beginner", "A square has four equal sides, so its perimeter is 4 × 3 = 12 cm."),
            ("What is the area of a rectangle 5 cm by 2 cm?", "7 cm²", "10 cm²", "14 cm²", "20 cm²", "b", "Beginner", "Rectangle area is length times width: 5 × 2 = 10 cm²."),
            ("How many sides does a hexagon have?", "5", "6", "7", "8", "b", "Beginner", "A hexagon is a polygon with six sides."),
            ("The angles in a triangle add up to how many degrees?", "90", "180", "270", "360", "b", "Beginner", "The interior angles of any triangle sum to 180 degrees."),
        ],
        "Statistics": [
            ("What is the mean of 2, 4, and 6?", "3", "4", "5", "12", "b", "Beginner", "Add the values and divide by three: (2 + 4 + 6) / 3 = 4."),
            ("What is the median of 1, 3, 8?", "1", "3", "4", "8", "b", "Beginner", "The median is the middle value after sorting: 3."),
            ("What is the mode of 2, 2, 3, 5?", "2", "3", "4", "5", "a", "Beginner", "The mode is the value that appears most often: 2."),
            ("What is the range of 4, 7, 9?", "3", "5", "9", "20", "b", "Beginner", "Range equals largest minus smallest: 9 - 4 = 5."),
            ("Which chart is often useful for comparing categories?", "Bar chart", "A password prompt", "A file path", "A calculator display", "a", "Beginner", "Bar charts make category values easy to compare."),
        ],
        "DBMS": [
            ("In a relational database, data is commonly organized into what?", "Tables", "Slides", "Pixels", "Sound waves", "a", "Beginner", "Relational databases organize related data in tables."),
            ("What does a primary key do?", "Uniquely identifies a row", "Encrypts every column", "Sorts all tables", "Creates a backup", "a", "Beginner", "A primary key uniquely identifies each record in a table."),
            ("What does SQL commonly help users do?", "Query and manage relational data", "Draw images", "Compile hardware", "Route network cables", "a", "Beginner", "SQL is a language used to query and manage relational databases."),
            ("A row in a database table is also called a what?", "Record", "Protocol", "Loop", "Pixel", "a", "Beginner", "A row represents one record or entity instance."),
            ("Why link tables with a foreign key?", "To represent a relationship between records", "To increase screen brightness", "To rename a database", "To remove all constraints", "a", "Beginner", "A foreign key refers to another table's key to connect related records."),
        ],
        "Computer Networks": [
            ("What does a router typically do?", "Forwards data between networks", "Edits documents", "Stores passwords in plain text", "Displays web pages", "a", "Beginner", "Routers direct packets between different networks."),
            ("What does IP help identify in a network?", "A device or interface address", "A keyboard layout", "A file extension", "A screen resolution", "a", "Beginner", "An IP address identifies a network interface for communication."),
            ("Which is a common web transfer protocol?", "HTTP", "JPEG", "RAM", "HDMI", "a", "Beginner", "HTTP is used to transfer web resources between clients and servers."),
            ("What is a LAN?", "A local area network", "A large array number", "A programming language", "A storage format", "a", "Beginner", "A LAN connects devices within a limited local area."),
            ("What is bandwidth commonly a measure of?", "Data transfer capacity", "Screen size", "Battery weight", "CPU temperature", "a", "Beginner", "Bandwidth describes the capacity of a connection to carry data over time."),
        ],
        "Data Structures": [
            ("Which structure follows last-in, first-out?", "Stack", "Queue", "Tree root", "Graph edge", "a", "Beginner", "A stack removes the most recently added item first."),
            ("Which structure commonly follows first-in, first-out?", "Queue", "Stack", "Set", "Class", "a", "Beginner", "A queue serves the item that has been waiting the longest first."),
            ("What is an array commonly used to store?", "An ordered collection of values", "Only network addresses", "A single condition", "A password hash only", "a", "Beginner", "Arrays store multiple values in an ordered structure."),
            ("In a linked list, nodes are connected using what?", "References or links", "SQL commands", "Angles", "Ports only", "a", "Beginner", "Each linked-list node refers to another node in the structure."),
            ("Which traversal checks each item in sequence until a match?", "Linear search", "Binary formatting", "Inheritance", "Compilation", "a", "Beginner", "A linear search examines elements one by one until it finds the target."),
        ],
        "Operating Systems": [
            ("What is a process?", "A program in execution", "A network cable", "A database column", "A graphics format", "a", "Beginner", "A process is a running instance of a program."),
            ("What does an operating system help manage?", "Hardware and software resources", "Only document colors", "Internet domain names only", "The physical keyboard layout only", "a", "Beginner", "An OS coordinates resources such as memory, processors, and devices."),
            ("What is virtual memory used for?", "Extending memory management using storage", "Increasing monitor size", "Replacing all files", "Disabling processes", "a", "Beginner", "Virtual memory lets the OS use storage to support memory management."),
            ("Which component schedules processes on a CPU?", "Operating system scheduler", "Text editor", "Web browser theme", "Spreadsheet cell", "a", "Beginner", "The scheduler selects which ready process receives CPU time."),
            ("What is a file system responsible for?", "Organizing and locating stored files", "Cooling the CPU", "Encrypting network cables", "Drawing interface icons", "a", "Beginner", "A file system organizes data and metadata on storage devices."),
        ],
    }
