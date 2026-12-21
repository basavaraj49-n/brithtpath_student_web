"""Repeatable, data-preserving academic schema migration and demo curriculum seed."""


def table_columns(db, table):
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def add_column(db, table, name, definition):
    if name not in table_columns(db, table):
        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def migrate_academic(db):
    """Add academic relationships without dropping or rebuilding existing records."""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS courses (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, code TEXT NOT NULL UNIQUE,
      description TEXT NOT NULL DEFAULT '', duration_years INTEGER NOT NULL DEFAULT 3,
      total_semesters INTEGER NOT NULL DEFAULT 6, is_active INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS engineering_branches (
      id INTEGER PRIMARY KEY AUTOINCREMENT, course_id INTEGER NOT NULL REFERENCES courses(id),
      name TEXT NOT NULL, code TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
      total_semesters INTEGER NOT NULL DEFAULT 8, is_active INTEGER NOT NULL DEFAULT 1,
      UNIQUE(course_id, code)
    );
    CREATE TABLE IF NOT EXISTS semesters (
      id INTEGER PRIMARY KEY AUTOINCREMENT, course_id INTEGER NOT NULL REFERENCES courses(id),
      branch_id INTEGER REFERENCES engineering_branches(id), semester_number INTEGER NOT NULL,
      semester_name TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1
    );
    """)

    add_column(db, "engineering_branches", "total_semesters", "INTEGER NOT NULL DEFAULT 8")
    add_column(db, "users", "course_id", "INTEGER REFERENCES courses(id)")
    add_column(db, "users", "branch_id", "INTEGER REFERENCES engineering_branches(id)")
    add_column(db, "users", "current_semester_id", "INTEGER REFERENCES semesters(id)")
    add_column(db, "subjects", "course_id", "INTEGER REFERENCES courses(id)")
    add_column(db, "subjects", "branch_id", "INTEGER REFERENCES engineering_branches(id)")
    add_column(db, "subjects", "semester_id", "INTEGER REFERENCES semesters(id)")
    add_column(db, "subjects", "is_active", "INTEGER NOT NULL DEFAULT 1")
    add_column(db, "topics", "is_active", "INTEGER NOT NULL DEFAULT 1")
    add_column(db, "questions", "is_active", "INTEGER NOT NULL DEFAULT 1")

    db.executescript("""
    CREATE INDEX IF NOT EXISTS idx_subject_academic ON subjects(course_id,branch_id,semester_id,is_active);
    CREATE INDEX IF NOT EXISTS idx_topics_subject_active ON topics(subject_id,is_active);
    CREATE INDEX IF NOT EXISTS idx_questions_topic_active ON questions(topic_id,is_active);
    CREATE INDEX IF NOT EXISTS idx_attempt_user_date ON quiz_attempts(user_id,submitted_at);
    """)

    courses = [
        ("Bachelor of Computer Applications", "BCA", "Computer applications and software development", 3, 6),
        ("Bachelor of Commerce", "B.COM", "Commerce and business studies", 3, 6),
        ("Bachelor of Arts", "BA", "Arts, humanities and social sciences", 3, 6),
        ("Bachelor of Business Administration", "BBA", "Management and business administration", 3, 6),
        ("Bachelor of Engineering", "BE", "Engineering and technology", 4, 8),
    ]
    db.executemany("INSERT OR IGNORE INTO courses(name,code,description,duration_years,total_semesters,is_active) VALUES(?,?,?,?,?,1)", courses)
    be = db.execute("SELECT id,total_semesters FROM courses WHERE code='BE'").fetchone()
    branches = [
        ("CSE", "Computer Science and Engineering"), ("ECE", "Electronics and Communication Engineering"),
        ("EEE", "Electrical and Electronics Engineering"), ("ME", "Mechanical Engineering"),
        ("CE", "Civil Engineering"), ("ISE", "Information Science and Engineering"),
        ("AI & ML", "Artificial Intelligence and Machine Learning"),
        ("AI & DS", "Artificial Intelligence and Data Science"),
    ]
    if be:
        db.executemany("INSERT OR IGNORE INTO engineering_branches(course_id,name,code,description,total_semesters,is_active) VALUES(?,?,?,?,?,1)",
                       [(be["id"], name, code, name, be["total_semesters"]) for code, name in branches])

    # Deduplicate NULL-branch semester rows left by older SQLite UNIQUE semantics, preserving one ID
    # and remapping existing users and subjects before removing only excess structure duplicates.
    duplicate_groups = db.execute("""SELECT course_id,semester_number,MIN(id) AS keep_id
        FROM semesters WHERE branch_id IS NULL GROUP BY course_id,semester_number HAVING COUNT(*)>1""").fetchall()
    for group in duplicate_groups:
        keep_id = group["keep_id"]
        duplicate_ids = [r["id"] for r in db.execute(
            "SELECT id FROM semesters WHERE course_id=? AND branch_id IS NULL AND semester_number=? AND id<>? AND is_active=1",
            (group["course_id"], group["semester_number"], keep_id))]
        for duplicate_id in duplicate_ids:
            db.execute("UPDATE users SET current_semester_id=? WHERE current_semester_id=?", (keep_id, duplicate_id))
            db.execute("UPDATE subjects SET semester_id=? WHERE semester_id=?", (keep_id, duplicate_id))
            db.execute("UPDATE semesters SET is_active=0 WHERE id=?", (duplicate_id,))

    for course in db.execute("SELECT id,code,total_semesters FROM courses").fetchall():
        if course["code"] == "BE":
            for branch in db.execute("SELECT id,total_semesters FROM engineering_branches WHERE course_id=?", (course["id"],)).fetchall():
                ensure_semesters(db, course["id"], branch["id"], branch["total_semesters"] or course["total_semesters"])
        else:
            ensure_semesters(db, course["id"], None, course["total_semesters"])

    # Historical course and subject mapping is intentionally limited to the known original records.
    bca = db.execute("SELECT id FROM courses WHERE code='BCA'").fetchone()
    if bca:
        sem1 = db.execute("SELECT id FROM semesters WHERE course_id=? AND branch_id IS NULL AND semester_number=1", (bca["id"],)).fetchone()
        sem2 = db.execute("SELECT id FROM semesters WHERE course_id=? AND branch_id IS NULL AND semester_number=2", (bca["id"],)).fetchone()
        if sem1:
            db.execute("UPDATE subjects SET course_id=COALESCE(course_id,?), branch_id=NULL, semester_id=COALESCE(semester_id,?) WHERE slug IN ('python','mathematics')", (bca["id"], sem1["id"]))
        if sem2:
            db.execute("UPDATE subjects SET course_id=COALESCE(course_id,?), branch_id=NULL, semester_id=COALESCE(semester_id,?) WHERE slug='computer-science'", (bca["id"], sem2["id"]))
        if sem1:
            # Existing accounts predate academic fields; map them to the historic BCA demo track.
            db.execute("UPDATE users SET course_id=?,branch_id=NULL,current_semester_id=? WHERE course_id IS NULL",
                       (bca["id"], sem1["id"]))

    _seed_demo_subjects(db)
    _create_integrity_triggers(db)
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_semester_course_number ON semesters(course_id,semester_number) WHERE branch_id IS NULL AND is_active=1")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_semester_branch_number ON semesters(course_id,branch_id,semester_number) WHERE branch_id IS NOT NULL AND is_active=1")
    db.commit()


def ensure_semesters(db, course_id, branch_id, count):
    """Create missing semesters and retain existing semester IDs and edits."""
    for number in range(1, max(0, int(count)) + 1):
        if branch_id is None:
            db.execute("""INSERT INTO semesters(course_id,branch_id,semester_number,semester_name,is_active)
                SELECT ?,NULL,?,?,1 WHERE NOT EXISTS
                (SELECT 1 FROM semesters WHERE course_id=? AND branch_id IS NULL AND semester_number=?)""",
                       (course_id, number, f"Semester {number}", course_id, number))
        else:
            db.execute("""INSERT INTO semesters(course_id,branch_id,semester_number,semester_name,is_active)
                SELECT ?,?,?,?,1 WHERE NOT EXISTS
                (SELECT 1 FROM semesters WHERE course_id=? AND branch_id=? AND semester_number=?)""",
                       (course_id, branch_id, number, f"Semester {number}", course_id, branch_id, number))


def _seed_demo_subjects(db):
    """Seed clearly marked illustrative curriculum rows; never create fake questions/results."""
    definitions = {
        "BCA": {1: ["Programming Fundamentals", "Computer Fundamentals", "Mathematics", "Communication Skills"],
                2: ["Data Structures", "Database Management Systems", "Web Development", "Discrete Mathematics"]},
        "B.COM": {1: ["Financial Accounting", "Business Economics", "Business Communication", "Business Organisation"]},
        "BA": {1: ["English", "History", "Political Science", "Economics"]},
        "BBA": {1: ["Principles of Management", "Business Economics", "Financial Accounting", "Business Communication"]},
    }
    for code, semesters in definitions.items():
        course = db.execute("SELECT id FROM courses WHERE code=?", (code,)).fetchone()
        if not course:
            continue
        for number, names in semesters.items():
            semester = db.execute("SELECT id FROM semesters WHERE course_id=? AND branch_id IS NULL AND semester_number=?", (course["id"], number)).fetchone()
            if semester:
                for name in names:
                    slug = f"{name.lower().replace(' ', '-').replace('&', 'and')}-{code.lower().replace('.', '')}"
                    db.execute("INSERT OR IGNORE INTO subjects(course_id,branch_id,semester_id,name,slug,description,is_active) VALUES(?,NULL,?,?,?, ?,1)",
                               (course["id"], semester["id"], name, slug, "Illustrative curriculum example; customize for your institution."))
    be = db.execute("SELECT id FROM courses WHERE code='BE'").fetchone()
    if not be:
        return
    branch_subjects = {
        "CSE": ["Engineering Mathematics", "Programming Fundamentals", "Engineering Physics", "Basic Electrical Engineering"],
        "ECE": ["Engineering Mathematics", "Basic Electronics", "Engineering Physics", "Electrical Circuits"],
    }
    for code, names in branch_subjects.items():
        branch = db.execute("SELECT id FROM engineering_branches WHERE course_id=? AND code=?", (be["id"], code)).fetchone()
        semester = db.execute("SELECT id FROM semesters WHERE course_id=? AND branch_id=? AND semester_number=1", (be["id"], branch["id"])).fetchone() if branch else None
        if semester:
            for name in names:
                slug = f"{name.lower().replace(' ', '-').replace('&', 'and')}-{code.lower()}"
                db.execute("INSERT OR IGNORE INTO subjects(course_id,branch_id,semester_id,name,slug,description,is_active) VALUES(?,?,?,?,?,?,1)",
                           (be["id"], branch["id"], semester["id"], name, slug, "Illustrative curriculum example; customize for your institution."))


def _create_integrity_triggers(db):
    """Guard subject/semester and branch/course consistency for web and direct DB writes."""
    db.executescript("""
    CREATE TRIGGER IF NOT EXISTS subjects_academic_insert
    BEFORE INSERT ON subjects
    WHEN NEW.semester_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM semesters sem WHERE sem.id=NEW.semester_id AND sem.course_id=NEW.course_id
        AND sem.branch_id IS NEW.branch_id
    )
    BEGIN SELECT RAISE(ABORT, 'subject academic hierarchy mismatch'); END;
    CREATE TRIGGER IF NOT EXISTS subjects_academic_update
    BEFORE UPDATE OF course_id,branch_id,semester_id ON subjects
    WHEN NEW.semester_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM semesters sem WHERE sem.id=NEW.semester_id AND sem.course_id=NEW.course_id
        AND sem.branch_id IS NEW.branch_id
    )
    BEGIN SELECT RAISE(ABORT, 'subject academic hierarchy mismatch'); END;
    CREATE TRIGGER IF NOT EXISTS semesters_branch_insert
    BEFORE INSERT ON semesters WHEN NEW.branch_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM engineering_branches b WHERE b.id=NEW.branch_id AND b.course_id=NEW.course_id
    )
    BEGIN SELECT RAISE(ABORT, 'semester branch course mismatch'); END;
    CREATE TRIGGER IF NOT EXISTS semesters_branch_update
    BEFORE UPDATE OF course_id,branch_id ON semesters WHEN NEW.branch_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM engineering_branches b WHERE b.id=NEW.branch_id AND b.course_id=NEW.course_id
    )
    BEGIN SELECT RAISE(ABORT, 'semester branch course mismatch'); END;
    """)
