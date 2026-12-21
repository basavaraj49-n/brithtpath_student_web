"""Additive academic hierarchy migration for BrightPath's existing SQLite database."""

import sqlite3


def _columns(db, table):
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def _add_column(db, table, name, definition):
    if name not in _columns(db, table):
        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def migrate_hierarchy(db):
    """Add departments, specializations, and academic years without dropping records."""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS departments (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL COLLATE NOCASE UNIQUE,
      code TEXT NOT NULL COLLATE NOCASE UNIQUE,
      description TEXT NOT NULL DEFAULT '',
      is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))
    );
    CREATE TABLE IF NOT EXISTS specializations (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      course_id INTEGER NOT NULL REFERENCES courses(id),
      name TEXT NOT NULL,
      code TEXT NOT NULL,
      description TEXT NOT NULL DEFAULT '',
      is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
      UNIQUE(course_id, code)
    );
    CREATE TABLE IF NOT EXISTS academic_years (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      course_id INTEGER NOT NULL REFERENCES courses(id),
      year_number INTEGER NOT NULL,
      year_name TEXT NOT NULL,
      is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
      UNIQUE(course_id, year_number)
    );
    CREATE INDEX IF NOT EXISTS idx_specializations_course ON specializations(course_id,is_active);
    CREATE INDEX IF NOT EXISTS idx_academic_years_course ON academic_years(course_id,is_active,year_number);
    """)
    _add_column(db, "courses", "department_id", "INTEGER REFERENCES departments(id)")
    _add_column(db, "semesters", "academic_year_id", "INTEGER REFERENCES academic_years(id)")
    _add_column(db, "users", "department_id", "INTEGER REFERENCES departments(id)")
    _add_column(db, "users", "specialization_id", "INTEGER REFERENCES specializations(id)")
    _add_column(db, "users", "admission_year", "INTEGER")
    _add_column(db, "users", "current_academic_year_id", "INTEGER REFERENCES academic_years(id)")
    _add_column(db, "subjects", "specialization_id", "INTEGER REFERENCES specializations(id)")
    _add_column(db, "quiz_attempts", "topic_name_snapshot", "TEXT")
    _add_column(db, "quiz_attempts", "subject_name_snapshot", "TEXT")

    department_rows = [
      ("Arts", "ARTS"), ("Science", "SCI"), ("Commerce", "COM"),
      ("Computer Applications", "CA"), ("Business Administration", "BUS"),
      ("Engineering", "ENG"),
    ]
    db.executemany("INSERT OR IGNORE INTO departments(name,code) VALUES(?,?)", department_rows)
    departments = {r["code"]: r["id"] for r in db.execute("SELECT id,code FROM departments")}
    course_departments = {
      "BA": "ARTS", "BSC": "SCI", "B.COM": "COM", "BCA": "CA",
      "BBA": "BUS", "BE": "ENG", "BTECH": "ENG",
    }
    db.execute("INSERT OR IGNORE INTO courses(name,code,description,duration_years,total_semesters,is_active) VALUES(?,?,?,?,?,1)",
               ("Bachelor of Science", "BSc", "Science and mathematics", 3, 6))
    db.execute("INSERT OR IGNORE INTO courses(name,code,description,duration_years,total_semesters,is_active) VALUES(?,?,?,?,?,1)",
               ("Bachelor of Technology", "BTech", "Engineering and technology", 4, 8))
    # Match course codes case-insensitively and associate existing rows to their departments.
    courses = db.execute("SELECT id,code,duration_years,total_semesters FROM courses").fetchall()
    for course in courses:
      code = course["code"].upper()
      dept_code = course_departments.get(code)
      if dept_code:
        db.execute("UPDATE courses SET department_id=COALESCE(department_id,?) WHERE id=?", (departments[dept_code],course["id"]))
      years = max(1, int(course["duration_years"] or 1))
      for number in range(1, years + 1):
        db.execute("INSERT OR IGNORE INTO academic_years(course_id,year_number,year_name) VALUES(?,?,?)",
                   (course["id"],number,f"Year {number}"))
      for number in range(1, max(0, int(course["total_semesters"] or 0)) + 1):
        db.execute("INSERT OR IGNORE INTO semesters(course_id,branch_id,semester_number,semester_name) VALUES(?,NULL,?,?)",
                   (course["id"], number, f"Semester {number}"))
      year_ids = {r["year_number"]: r["id"] for r in db.execute("SELECT id,year_number FROM academic_years WHERE course_id=?",(course["id"],))}
      semesters = db.execute("SELECT id,semester_number FROM semesters WHERE course_id=?",(course["id"],)).fetchall()
      for sem in semesters:
        year_number = min(years, max(1, (sem["semester_number"] + 1) // 2))
        db.execute("UPDATE semesters SET academic_year_id=COALESCE(academic_year_id,?) WHERE id=?",(year_ids[year_number],sem["id"]))

    specialization_map = {
      "BA": ["English", "History", "Economics", "Political Science", "Sociology"],
      "BSC": ["Physics, Chemistry and Mathematics (PCM)", "Chemistry, Botany and Zoology (CBZ)", "Computer Science", "Mathematics", "Physics", "Chemistry"],
      "B.COM": ["General Commerce", "Accounting and Finance", "Computer Applications"],
      "BCA": ["Computer Applications"],
      "BBA": ["General Management", "Finance", "Marketing", "Human Resource Management"],
      "BE": ["Computer Science and Engineering (CSE)", "Electronics and Communication Engineering (ECE)", "Electrical and Electronics Engineering (EEE)", "Mechanical Engineering", "Civil Engineering", "Artificial Intelligence and Data Science", "Information Science and Engineering"],
      "BTECH": ["Computer Science and Engineering (CSE)", "Electronics and Communication Engineering (ECE)", "Electrical and Electronics Engineering (EEE)", "Mechanical Engineering", "Civil Engineering", "Artificial Intelligence and Data Science", "Information Science and Engineering"],
    }
    for course in db.execute("SELECT id,code FROM courses").fetchall():
      names = specialization_map.get(course["code"].upper(), [])
      for name in names:
        code = name[name.rfind("(") + 1:name.rfind(")")].strip().upper() if "(" in name and ")" in name else "".join(ch for ch in name.upper() if ch.isalnum())[:20]
        db.execute("INSERT OR IGNORE INTO specializations(course_id,name,code) VALUES(?,?,?)",(course["id"],name,code))
      # Engineering branches are represented in the common specialization hierarchy too.
      for branch in db.execute("SELECT name,code,description FROM engineering_branches WHERE course_id=?",(course["id"],)).fetchall():
        db.execute("INSERT OR IGNORE INTO specializations(course_id,name,code,description) VALUES(?,?,?,?)",
                   (course["id"],branch["name"],branch["code"],branch["description"]))
    # BTech is its own configurable degree and starts with the same branch catalog as BE.
    be = db.execute("SELECT id FROM courses WHERE upper(code)='BE'").fetchone()
    btech = db.execute("SELECT id,total_semesters FROM courses WHERE upper(code)='BTECH'").fetchone()
    if be and btech:
      for branch in db.execute("SELECT name,code,description FROM engineering_branches WHERE course_id=?",(be["id"],)).fetchall():
        db.execute("INSERT OR IGNORE INTO engineering_branches(course_id,name,code,description,total_semesters) VALUES(?,?,?,?,?)",
                   (btech["id"],branch["name"],branch["code"],branch["description"],btech["total_semesters"]))
      for branch in db.execute("SELECT id,total_semesters FROM engineering_branches WHERE course_id=?",(btech["id"],)).fetchall():
        for number in range(1, int(branch["total_semesters"] or btech["total_semesters"]) + 1):
          db.execute("INSERT OR IGNORE INTO semesters(course_id,branch_id,semester_number,semester_name) VALUES(?,?,?,?)",
                     (btech["id"],branch["id"],number,f"Semester {number}"))
          year_number = min(4, max(1, (number + 1) // 2))
          year_id = db.execute("SELECT id FROM academic_years WHERE course_id=? AND year_number=?",(btech["id"],year_number)).fetchone()[0]
          db.execute("UPDATE semesters SET academic_year_id=COALESCE(academic_year_id,?) WHERE course_id=? AND branch_id=? AND semester_number=?",
                     (year_id,btech["id"],branch["id"],number))

    # Backfill academic labels for accounts and branch-specific subjects from their existing IDs.
    db.execute("""UPDATE users SET department_id=(SELECT department_id FROM courses WHERE id=users.course_id)
        WHERE department_id IS NULL AND course_id IS NOT NULL""")
    db.execute("""UPDATE users SET specialization_id=(SELECT id FROM specializations WHERE course_id=users.course_id
        AND code=(SELECT code FROM engineering_branches WHERE id=users.branch_id) LIMIT 1)
        WHERE specialization_id IS NULL AND branch_id IS NOT NULL""")
    db.execute("""UPDATE users SET specialization_id=(SELECT id FROM specializations WHERE course_id=users.course_id ORDER BY id LIMIT 1)
        WHERE specialization_id IS NULL AND branch_id IS NULL AND course_id IS NOT NULL""")
    db.execute("""UPDATE users SET current_academic_year_id=(SELECT academic_year_id FROM semesters WHERE id=users.current_semester_id)
        WHERE current_academic_year_id IS NULL AND current_semester_id IS NOT NULL""")
    db.execute("""UPDATE users SET admission_year=CAST(strftime('%Y','now') AS INTEGER)-COALESCE(
        (SELECT year_number-1 FROM academic_years WHERE id=users.current_academic_year_id),0)
        WHERE admission_year IS NULL AND course_id IS NOT NULL""")
    db.execute("""UPDATE quiz_attempts SET topic_name_snapshot=COALESCE(topic_name_snapshot,(SELECT name FROM topics WHERE id=quiz_attempts.topic_id)),
        subject_name_snapshot=COALESCE(subject_name_snapshot,(SELECT name FROM subjects WHERE id=quiz_attempts.subject_id))""")
    db.execute("""UPDATE subjects SET specialization_id=(SELECT id FROM specializations WHERE course_id=subjects.course_id
        AND code=(SELECT code FROM engineering_branches WHERE id=subjects.branch_id) LIMIT 1)
        WHERE specialization_id IS NULL AND branch_id IS NOT NULL""")
    db.execute("""UPDATE subjects SET specialization_id=(SELECT sp.id FROM specializations sp
        WHERE sp.course_id=subjects.course_id AND lower(sp.name)=lower(subjects.name) LIMIT 1)
        WHERE specialization_id IS NULL AND course_id=(SELECT id FROM courses WHERE upper(code)='BA')""")
    seed_sample_catalog(db)
    _create_hierarchy_triggers(db)
    db.commit()


def _create_hierarchy_triggers(db):
    db.executescript("""
    CREATE TRIGGER IF NOT EXISTS users_academic_insert
    BEFORE INSERT ON users WHEN NEW.course_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM courses c JOIN semesters sem ON sem.id=NEW.current_semester_id
      JOIN academic_years ay ON ay.id=NEW.current_academic_year_id
      WHERE c.id=NEW.course_id AND c.department_id=NEW.department_id
        AND sem.course_id=c.id AND sem.branch_id IS NEW.branch_id
        AND sem.academic_year_id=ay.id AND ay.course_id=c.id
        AND (NEW.specialization_id IS NULL OR EXISTS (
          SELECT 1 FROM specializations sp WHERE sp.id=NEW.specialization_id AND sp.course_id=c.id
            AND ((NEW.branch_id IS NULL AND NOT EXISTS (SELECT 1 FROM engineering_branches b WHERE b.course_id=c.id AND b.code=sp.code))
              OR EXISTS (SELECT 1 FROM engineering_branches b WHERE b.id=NEW.branch_id AND b.course_id=c.id AND b.code=sp.code))
        ))
    ) BEGIN SELECT RAISE(ABORT,'student academic hierarchy mismatch'); END;
    CREATE TRIGGER IF NOT EXISTS users_academic_update
    BEFORE UPDATE OF department_id,course_id,branch_id,specialization_id,current_academic_year_id,current_semester_id ON users
    WHEN NEW.course_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM courses c JOIN semesters sem ON sem.id=NEW.current_semester_id
      JOIN academic_years ay ON ay.id=NEW.current_academic_year_id
      WHERE c.id=NEW.course_id AND c.department_id=NEW.department_id
        AND sem.course_id=c.id AND sem.branch_id IS NEW.branch_id
        AND sem.academic_year_id=ay.id AND ay.course_id=c.id
        AND (NEW.specialization_id IS NULL OR EXISTS (
          SELECT 1 FROM specializations sp WHERE sp.id=NEW.specialization_id AND sp.course_id=c.id
            AND ((NEW.branch_id IS NULL AND NOT EXISTS (SELECT 1 FROM engineering_branches b WHERE b.course_id=c.id AND b.code=sp.code))
              OR EXISTS (SELECT 1 FROM engineering_branches b WHERE b.id=NEW.branch_id AND b.course_id=c.id AND b.code=sp.code))
        ))
    ) BEGIN SELECT RAISE(ABORT,'student academic hierarchy mismatch'); END;
    CREATE TRIGGER IF NOT EXISTS subjects_specialization_insert
    BEFORE INSERT ON subjects WHEN NEW.specialization_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM specializations sp WHERE sp.id=NEW.specialization_id AND sp.course_id=NEW.course_id
        AND ((NEW.branch_id IS NULL AND NOT EXISTS (SELECT 1 FROM engineering_branches b WHERE b.course_id=NEW.course_id AND b.code=sp.code))
          OR EXISTS (SELECT 1 FROM engineering_branches b WHERE b.id=NEW.branch_id AND b.course_id=NEW.course_id AND b.code=sp.code))
    ) BEGIN SELECT RAISE(ABORT,'subject specialization hierarchy mismatch'); END;
    CREATE TRIGGER IF NOT EXISTS subjects_specialization_update
    BEFORE UPDATE OF course_id,branch_id,specialization_id ON subjects WHEN NEW.specialization_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM specializations sp WHERE sp.id=NEW.specialization_id AND sp.course_id=NEW.course_id
        AND ((NEW.branch_id IS NULL AND NOT EXISTS (SELECT 1 FROM engineering_branches b WHERE b.course_id=NEW.course_id AND b.code=sp.code))
          OR EXISTS (SELECT 1 FROM engineering_branches b WHERE b.id=NEW.branch_id AND b.course_id=NEW.course_id AND b.code=sp.code))
    ) BEGIN SELECT RAISE(ABORT,'subject specialization hierarchy mismatch'); END;
    """)


def seed_sample_catalog(db):
    """Create an illustrative, editable catalog; example topics never create fake scores."""
    # Subject names include their path because the original subjects table has a global name key.
    curriculum = {
      "BCA": {None: {3:[("Python Programming (BCA Year 2)",["loops","functions"]) ,("Database Management Systems (BCA)",["dbms","data-structures"]),("Operating Systems (BCA)",[])],
                    4:[("Java Programming (BCA)",[]),("Computer Networks (BCA)",[]), ("Software Engineering (BCA)",[])],
                    5:[("Web Development (BCA)",[]),("Data Analytics (BCA)",[]),("Cybersecurity (BCA)",[])],
                    6:[("Machine Learning (BCA)",[]),("Cloud Computing (BCA)",[]),("Project Work (BCA)",[])]}},
      "BE": {"CSE": {3:[("Data Structures (BE CSE)",["data-structures","dbms"]),("Object-Oriented Programming (BE CSE)",[]),("Computer Organization (BE CSE)",[])],
                         5:[("Operating Systems (BE CSE)",[]),("Computer Networks (BE CSE)",[]),("Software Engineering (BE CSE)",[]),("Artificial Intelligence (BE CSE)",[])],
                         7:[("Machine Learning (BE CSE)",[]),("Cloud Computing (BE CSE)",[]),("Cybersecurity (BE CSE)",[]),("Final Year Project (BE CSE)",[])]},
              "ECE": {3:[("Electronic Devices (BE ECE)",[]),("Digital Electronics (BE ECE)",[])],4:[("Analog Circuits (BE ECE)",[])],5:[("Signals and Systems (BE ECE)",[]),("Communication Systems (BE ECE)",[])],6:[("Microprocessors (BE ECE)",[]),("VLSI Design (BE ECE)",[]),("Embedded Systems (BE ECE)",[])]},
              "EEE": {3:[("Electrical Machines (BE EEE)",[]),("Power Systems (BE EEE)",[])],5:[("Control Systems (BE EEE)",[]),("Power Electronics (BE EEE)",[])]},
              "ME": {3:[("Thermodynamics (BE Mechanical)",[]),("Fluid Mechanics (BE Mechanical)",[])],5:[("Manufacturing Technology (BE Mechanical)",[]),("Machine Design (BE Mechanical)",[]),("Heat Transfer (BE Mechanical)",[])]},
              "CE": {3:[("Surveying (BE Civil)",[]),("Strength of Materials (BE Civil)",[])],5:[("Structural Analysis (BE Civil)",[]),("Geotechnical Engineering (BE Civil)",[])]},
              "AI & DS": {3:[("Data Structures (BE AI DS)",["data-structures"]),("Statistics for Data Science (BE AI DS)",[])],5:[("Machine Learning (BE AI DS)",[]),("Data Engineering (BE AI DS)",[])]},
              "ISE": {3:[("Data Structures (BE ISE)",["data-structures"]),("Database Systems (BE ISE)",["dbms"])],5:[("Web Technologies (BE ISE)",[]),("Software Engineering (BE ISE)",[])]}},
      "BA": {"ENGLISH": {1:[("English Literature (BA English)",["english-literature"]),("English Grammar (BA English)",["english-grammar"])],3:[("Literary Criticism (BA English)",[])]},
             "HISTORY": {1:[("World History (BA History)",[])],3:[("Modern Indian History (BA History)",[])]},
             "ECONOMICS": {1:[("Microeconomics (BA Economics)",[])],3:[("Macroeconomics (BA Economics)",[])]},
             "POLITICALSCIENCE": {1:[("Political Theory (BA Political Science)",[])],3:[("Comparative Politics (BA Political Science)",[])]},
             "SOCIOLOGY": {1:[("Introduction to Sociology (BA Sociology)",[])],3:[("Social Institutions (BA Sociology)",[])]}},
      "BSC": {"PHYSICS": {1:[("Physics Foundations (BSc)",[])],3:[("Mechanics and Waves (BSc Physics)",[])]},
              "CHEMISTRY": {1:[("Chemistry Foundations (BSc)",[])],3:[("Organic Chemistry (BSc)",[])]},
              "MATHEMATICS": {1:[("Mathematics Foundations (BSc)",[])],3:[("Linear Algebra (BSc)",[])]},
              "COMPUTERSCIENCE": {1:[("Computer Science Foundations (BSc)",["data-structures"])],3:[("Programming and Data Structures (BSc)",["data-structures"])]},
              "PCM": {1:[("Mathematics (BSc PCM)",[]), ("Physics (BSc PCM)",[]), ("Chemistry (BSc PCM)",[])]},
              "CBZ": {1:[("Chemistry (BSc CBZ)",[]),("Botany (BSc CBZ)",[]),("Zoology (BSc CBZ)",[])]}},
      "B.COM": {"GENERALCOMMERCE": {1:[("Financial Accounting (BCom)",[]),("Business Law (BCom)",[])],3:[("Corporate Accounting (BCom)",[]),("Business Economics (BCom)",[])]},
                "ACCOUNTINGANDFINANCE": {1:[("Accounting Principles (BCom Finance)",[])],3:[("Taxation (BCom Finance)",[]),("Cost Accounting (BCom Finance)",[])]},
                "COMPUTERAPPLICATIONS": {1:[("Computer Applications (BCom)",[])],3:[("Business Information Systems (BCom)",[])]}},
      "BBA": {"GENERALMANAGEMENT": {1:[("Principles of Management (BBA)",[])],3:[("Organizational Behaviour (BBA)",[])]},
              "FINANCE": {1:[("Financial Accounting (BBA Finance)",[])],3:[("Financial Management (BBA Finance)",[])]},
              "MARKETING": {1:[("Marketing Principles (BBA)",[])],3:[("Consumer Behaviour (BBA)",[])]},
              "HUMANRESOURCEMANAGEMENT": {1:[("Human Resource Foundations (BBA)",[])],3:[("Talent Management (BBA)",[])]}},
    }
    curriculum["BTECH"] = curriculum["BE"]
    for course_code, by_spec in curriculum.items():
      course=db.execute("SELECT id FROM courses WHERE upper(code)=upper(?)",(course_code,)).fetchone()
      if not course: continue
      course_id=course["id"]
      for spec_code, semesters in by_spec.items():
        branch=db.execute("SELECT id FROM engineering_branches WHERE course_id=? AND code=?",(course_id,spec_code)).fetchone() if spec_code else None
        spec=db.execute("SELECT id FROM specializations WHERE course_id=? AND code=?",(course_id,spec_code)).fetchone() if spec_code else None
        if spec_code and not spec:
          spec=db.execute("SELECT id FROM specializations WHERE course_id=? AND upper(replace(name,' ',''))=? LIMIT 1",(course_id,spec_code)).fetchone()
        branch_id=branch["id"] if branch else None
        spec_id=spec["id"] if spec else None
        for semester_number, definitions in semesters.items():
          semester=db.execute("SELECT id FROM semesters WHERE course_id=? AND branch_id IS ? AND semester_number=?",(course_id,branch_id,semester_number)).fetchone()
          if not semester: continue
          for subject_name, source_slugs in definitions:
            if course_code == "BTECH": subject_name=subject_name.replace("(BE ","(BTech ")
            slug="".join(ch.lower() if ch.isalnum() else "-" for ch in subject_name).strip("-")
            db.execute("INSERT OR IGNORE INTO subjects(course_id,branch_id,semester_id,specialization_id,name,slug,description,is_active) VALUES(?,?,?,?,?,?,?,1)",
                       (course_id,branch_id,semester["id"],spec_id,subject_name,slug,"Illustrative sample curriculum; administrators can edit it."))
            subject=db.execute("SELECT id FROM subjects WHERE slug=?",(slug,)).fetchone()
            if not subject: continue
            topic_defs=[(db.execute("SELECT name,description,guidance FROM topics WHERE slug=? LIMIT 1",(source_slug,)).fetchone(),source_slug) for source_slug in source_slugs]
            topic_defs=[item for item in topic_defs if item[0]]
            while len(topic_defs)<2:
              n=len(topic_defs)+1
              topic_defs.append((None,"core-concepts" if n==1 else "applied-practice"))
            for index,(source,source_slug) in enumerate(topic_defs[:2]):
              topic_name=source["name"] if source else ("Core concepts" if index==0 else "Applied practice")
              topic_slug=f"{slug}-{source_slug}"
              db.execute("INSERT OR IGNORE INTO topics(subject_id,name,slug,description,guidance,is_active) VALUES(?,?,?,?,?,1)",
                         (subject["id"],topic_name,topic_slug,source["description"] if source else f"Build understanding and practise key ideas in {subject_name}.",source["guidance"] if source else "Review the main ideas|Work through an example|Check your understanding"))
              target=db.execute("SELECT id FROM topics WHERE subject_id=? AND slug=?",(subject["id"],topic_slug)).fetchone()
              source_topic=db.execute("SELECT id FROM topics WHERE slug=? LIMIT 1",(source_slug,)).fetchone() if source else None
              if target and source_topic:
                items=db.execute("SELECT question_text,option_a,option_b,option_c,option_d,correct_answer,difficulty,explanation FROM questions WHERE topic_id=?",(source_topic["id"],)).fetchall()
                for item in items:
                  exists=db.execute("SELECT 1 FROM questions WHERE topic_id=? AND question_text=?",(target["id"],item["question_text"])).fetchone()
                  if not exists:
                    db.execute("INSERT INTO questions(subject_id,topic_id,question_text,option_a,option_b,option_c,option_d,correct_answer,difficulty,explanation,is_active) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                               (subject["id"],target["id"],item["question_text"],item["option_a"],item["option_b"],item["option_c"],item["option_d"],item["correct_answer"],item["difficulty"],item["explanation"]))
              if target and source is None and source_slug in {"english-grammar","english-literature"}:
                bank=[
                  ("Which word is a noun in 'The student reads a book'?","student","reads","a","quickly","a","Beginner","Student names a person, so it is a noun."),
                  ("Choose the grammatically correct sentence.","She go to class.","She goes to class.","She going class.","She gone to class.","b","Beginner","A singular third-person subject takes 'goes' in the simple present."),
                  ("Which punctuation mark ends a direct question?","Comma","Full stop","Question mark","Colon","c","Beginner","A direct question ends with a question mark."),
                  ("In 'bright sunlight', what part of speech is 'bright'?","Adjective","Verb","Pronoun","Preposition","a","Beginner","Bright describes the noun sunlight, so it is an adjective."),
                  ("Which word is closest in meaning to 'begin'?","Finish","Start","Pause","Forget","b","Beginner","Start is a synonym for begin."),
                ]
                for question in bank:
                  exists=db.execute("SELECT 1 FROM questions WHERE topic_id=? AND question_text=?",(target["id"],question[0])).fetchone()
                  if not exists:
                    db.execute("INSERT INTO questions(subject_id,topic_id,question_text,option_a,option_b,option_c,option_d,correct_answer,difficulty,explanation,is_active) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                      (subject["id"],target["id"],*question))
