"""Integration tests for the BrightPath demo."""
import pytest
from app import create_app
from database import get_db


@pytest.fixture()
def app(tmp_path):
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False, "DATABASE": str(tmp_path / "test.db"), "SECRET_KEY": "test-secret"})
    with app.app_context():
        yield app


@pytest.fixture()
def client(app):
    return app.test_client()


def register(client, email="learner@example.com"):
    with client.application.app_context():
        db = get_db()
        department = db.execute("SELECT id FROM departments WHERE code='CA'").fetchone()["id"]
        course = db.execute("SELECT id FROM courses WHERE upper(code)='BCA'").fetchone()["id"]
        specialization = db.execute("SELECT id FROM specializations WHERE course_id=? ORDER BY id LIMIT 1", (course,)).fetchone()["id"]
        year = db.execute("SELECT id FROM academic_years WHERE course_id=? AND year_number=1", (course,)).fetchone()["id"]
        semester = db.execute("SELECT id FROM semesters WHERE course_id=? AND branch_id IS NULL AND academic_year_id=? AND semester_number=1", (course, year)).fetchone()["id"]
    return client.post("/register", data={"full_name": "Test Learner", "email": email, "password": "learning123", "confirm_password": "learning123", "department_id": department, "course_id": course, "specialization_id": specialization, "admission_year": 2026, "academic_year_id": year, "semester_id": semester}, follow_redirects=True)


def register_on_path(client, department_code, course_code, year_number, semester_number, spec_code=None, email="path@example.com"):
    with client.application.app_context():
        db=get_db()
        department=db.execute("SELECT id FROM departments WHERE code=?",(department_code,)).fetchone()["id"]
        course=db.execute("SELECT id FROM courses WHERE upper(code)=upper(?)",(course_code,)).fetchone()["id"]
        specialization=db.execute("SELECT id FROM specializations WHERE course_id=? AND code=?",(course,spec_code)).fetchone()["id"] if spec_code else None
        branch=db.execute("SELECT id FROM engineering_branches WHERE course_id=? AND code=?",(course,spec_code)).fetchone() if spec_code in {"CSE","ECE","EEE","ME","CE","AI & DS","ISE"} else None
        branch_id=branch["id"] if branch else None
        year=db.execute("SELECT id FROM academic_years WHERE course_id=? AND year_number=?",(course,year_number)).fetchone()["id"]
        semester=db.execute("SELECT id FROM semesters WHERE course_id=? AND branch_id IS ? AND academic_year_id=? AND semester_number=?",(course,branch_id,year,semester_number)).fetchone()["id"]
    return client.post("/register",data={"full_name":"Path Learner","email":email,"password":"learning123","confirm_password":"learning123","department_id":department,"course_id":course,"specialization_id":specialization,"admission_year":2026-year_number+1,"academic_year_id":year,"semester_id":semester},follow_redirects=True)


def test_seed_data_is_complete_and_idempotent(tmp_path):
    database_path = str(tmp_path / "seed.db")
    settings = {"TESTING": True, "WTF_CSRF_ENABLED": False, "DATABASE": database_path, "SECRET_KEY": "test-secret"}
    first_app = create_app(settings)
    with first_app.app_context():
        db = get_db()
        python_topics = db.execute("SELECT id FROM topics WHERE subject_id=(SELECT id FROM subjects WHERE slug='python')").fetchall()
        assert len(python_topics) == 4
        assert all(db.execute("SELECT COUNT(*) FROM questions WHERE topic_id=?", (topic["id"],)).fetchone()[0] >= 5 for topic in python_topics)
        initial_count = db.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    second_app = create_app(settings)
    with second_app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM questions").fetchone()[0] == initial_count


def test_csrf_protects_form_submissions(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "csrf.db"), "SECRET_KEY": "test-secret"})
    response = app.test_client().post("/register", data={"full_name": "Test", "email": "test@example.com"})
    assert response.status_code == 400


def test_registration_login_logout_and_protection(client):
    response = client.get("/dashboard")
    assert response.status_code == 302 and "/login" in response.location
    response = register(client)
    assert response.status_code == 200 and b"Welcome to BrightPath" in response.data
    assert client.get("/dashboard").status_code == 200
    client.post("/logout", follow_redirects=True)
    assert client.get("/dashboard").status_code == 302
    response = client.post("/login", data={"email": "learner@example.com", "password": "learning123"}, follow_redirects=True)
    assert response.status_code == 200 and b"Welcome back" in response.data


def test_duplicate_and_invalid_registration(client):
    register(client)
    client.post("/logout")
    response = register(client)
    assert b"already exists" in response.data
    response = client.post("/register", data={"full_name": "A", "email": "bad", "password": "123", "confirm_password": "123"})
    assert b"valid email" in response.data


def test_subject_quiz_scoring_storage_and_result(client, app):
    register(client)
    subject = client.get("/subjects/python")
    assert subject.status_code == 200 and b"Variables" in subject.data
    db = get_db()
    topic = db.execute("SELECT id FROM topics WHERE slug='variables'").fetchone()["id"]
    questions = db.execute("SELECT id,correct_answer FROM questions WHERE topic_id=? ORDER BY id", (topic,)).fetchall()
    assert len(questions) == 5
    page = client.get(f"/quiz/{topic}")
    assert page.status_code == 200
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    answers = {f"answer_{row['id']}": row["correct_answer"] for row in questions}
    response = client.post(f"/quiz/{topic}", data={**answers, "attempt_token": token}, follow_redirects=True)
    assert response.status_code == 200 and b"100" in response.data and b"correct out of 5" in response.data
    attempt = db.execute("SELECT * FROM quiz_attempts").fetchone()
    assert attempt["correct_count"] == 5 and attempt["percentage"] == 100
    assert db.execute("SELECT COUNT(*) FROM student_answers").fetchone()[0] == 5
    analytics=client.get("/analytics")
    assert analytics.status_code==200 and b"Subject comparison" in analytics.data and b"Filtered quiz history" in analytics.data
    with client.session_transaction() as browser_session:
        browser_session[f"quiz_token_{topic}"] = token
    replay = client.post(f"/quiz/{topic}", data={**answers, "attempt_token": token})
    assert replay.status_code == 302
    assert db.execute("SELECT COUNT(*) FROM quiz_attempts").fetchone()[0] == 1


def test_incomplete_answers_are_not_saved(client, app):
    register(client)
    db = get_db()
    topic = db.execute("SELECT id FROM topics WHERE slug='loops'").fetchone()["id"]
    client.get(f"/quiz/{topic}")
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    response = client.post(f"/quiz/{topic}", data={"attempt_token": token})
    assert b"answer every question" in response.data
    assert db.execute("SELECT COUNT(*) FROM quiz_attempts").fetchone()[0] == 0


def test_progress_and_recommendations_use_actual_results(client):
    register(client)
    db = get_db()
    topic = db.execute("SELECT id FROM topics WHERE slug='loops'").fetchone()["id"]
    questions = db.execute("SELECT id,correct_answer FROM questions WHERE topic_id=? ORDER BY id", (topic,)).fetchall()
    answers = {f"answer_{row['id']}": "a" if row["correct_answer"] != "a" else "b" for row in questions}
    client.get(f"/quiz/{topic}")
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    client.post(f"/quiz/{topic}", data={**answers, "attempt_token": token})
    assert b"Needs Practice" in client.get("/recommendations").data
    assert b"Quiz history" in client.get("/progress").data
    client.get(f"/quiz/{topic}")
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    perfect_answers = {f"answer_{row['id']}": row["correct_answer"] for row in questions}
    client.post(f"/quiz/{topic}", data={**perfect_answers, "attempt_token": token})
    recommendations = client.get("/recommendations").data
    assert b"Strong" in recommendations and b"Improved 100 pts" in recommendations
    assert client.get("/progress").data.count(b"history-item") == 2


def test_admin_role_is_enforced(client, app):
    register(client)
    assert client.get("/admin").status_code == 403
    client.post("/logout")
    db = get_db()
    from werkzeug.security import generate_password_hash
    db.execute("UPDATE users SET role='admin' WHERE email='learner@example.com'")
    db.commit()
    client.post("/login", data={"email": "learner@example.com", "password": "learning123"})
    response = client.get("/admin")
    assert response.status_code == 200 and b"Admin dashboard" in response.data
    topic_id = db.execute("SELECT id FROM topics WHERE slug='variables'").fetchone()["id"]
    response = client.post("/admin", data={
        "topic_id": topic_id, "question_text": "Which value is a string?",
        "option_a": "'hello'", "option_b": "42", "option_c": "True", "option_d": "3.0",
        "correct_answer": "a", "difficulty": "Beginner", "explanation": "Text in quotes is a string."
    }, follow_redirects=True)
    assert response.status_code == 200 and b"Question saved" in response.data
    assert db.execute("SELECT COUNT(*) FROM questions WHERE question_text='Which value is a string?'").fetchone()[0] == 1


def test_academic_api_scopes_engineering_semesters(client, app):
    with app.app_context():
        db = get_db()
        department_id = db.execute("SELECT id FROM departments WHERE code='ENG'").fetchone()["id"]
        course_id = db.execute("SELECT id FROM courses WHERE upper(code)='BE'").fetchone()["id"]
        specialization_id = db.execute("SELECT id FROM specializations WHERE course_id=? AND code='CSE'", (course_id,)).fetchone()["id"]
        year_id = db.execute("SELECT id FROM academic_years WHERE course_id=? AND year_number=2", (course_id,)).fetchone()["id"]
    response = client.get(f"/api/academic-options?department_id={department_id}&course_id={course_id}&specialization_id={specialization_id}&academic_year_id={year_id}")
    assert response.status_code == 200
    data = response.get_json()
    assert {item["semester_number"] for item in data["semesters"]} == {3, 4}
    assert len(data["courses"]) >= 1


def test_profile_and_admin_academic_pages_render(client, app):
    register(client)
    assert client.get("/profile").status_code == 200
    db = get_db()
    db.execute("UPDATE users SET role='admin' WHERE email='learner@example.com'")
    db.commit()
    for path in ["/admin/departments", "/admin/courses", "/admin/specializations", "/admin/branches",
                 "/admin/academic-years", "/admin/semesters", "/admin/subjects", "/admin/topics",
                 "/admin/students", "/admin/quiz-history", "/admin/messages"]:
        response = client.get(path)
        assert response.status_code == 200, path


def test_bca_year_two_subjects_and_quiz(client, app):
    register_on_path(client,"CA","BCA",2,3,"COMPUTERAPPLICATIONS")
    subjects=client.get("/subjects")
    assert b"Python Programming (BCA Year 2)" in subjects.data
    with app.app_context():
        topic=get_db().execute("SELECT t.id FROM topics t JOIN subjects s ON s.id=t.subject_id WHERE s.name='Python Programming (BCA Year 2)' ORDER BY t.id LIMIT 1").fetchone()["id"]
    quiz=client.get(f"/quiz/{topic}")
    assert quiz.status_code==200 and b"Question 1" in quiz.data


def test_engineering_branch_and_arts_specialization_are_isolated(client, app):
    register_on_path(client,"ENG","BE",2,3,"CSE","cse@example.com")
    subjects=client.get("/subjects").data
    assert b"Data Structures (BE CSE)" in subjects
    assert b"Electronic Devices (BE ECE)" not in subjects
    client.post("/logout")
    register_on_path(client,"ARTS","BA",1,1,"ENGLISH","arts@example.com")
    subjects=client.get("/subjects").data
    assert b"English Literature (BA English)" in subjects
    assert b"Microeconomics" not in subjects


def test_public_pages_contact_form_and_password_reset(client, app):
    for path in ["/about","/contact","/forgot-password"]:
        assert client.get(path).status_code==200
    response=client.post("/contact",data={"full_name":"Visitor","email":"visitor@example.com","subject":"Question","message":"Please help."},follow_redirects=True)
    assert response.status_code==200 and b"message has been sent" in response.data
    with app.app_context():
        db=get_db(); user=db.execute("SELECT id FROM users WHERE email='visitor@example.com'").fetchone()
        if not user:
            register(client,"reset@example.com")
            user=db.execute("SELECT id FROM users WHERE email='reset@example.com'").fetchone()
        import hashlib,time,secrets
        token=secrets.token_urlsafe(24); digest=hashlib.sha256(token.encode()).hexdigest(); now=int(time.time())
        db.execute("INSERT INTO password_reset_tokens(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",(digest,user["id"],now+1800,now)); db.commit()
    reset=client.post(f"/reset-password/{token}",data={"password":"newlearning123","confirm_password":"newlearning123"},follow_redirects=True)
    assert reset.status_code==200 and b"password has been updated" in reset.data
    client.post("/logout")
    assert client.post("/login",data={"email":"reset@example.com","password":"newlearning123"}).status_code==302


def test_create_admin_cli_command(client, app):
    result=app.test_cli_runner().invoke(args=["create-admin"],input="Terminal Admin\nterminal-admin@example.com\nlearning123\nlearning123\n")
    assert result.exit_code==0 and "Administrator account created" in result.output
    db=get_db()
    assert db.execute("SELECT role FROM users WHERE email='terminal-admin@example.com'").fetchone()["role"]=="admin"


def test_admin_can_add_dynamic_course_structure(client, app):
    register(client)
    db=get_db(); db.execute("UPDATE users SET role='admin' WHERE email='learner@example.com'"); db.commit()
    created=client.post("/admin/departments",data={"name":"Design","code":"DES","description":"Design studies"})
    assert created.status_code==200 and b"Department saved" in created.data
    department=db.execute("SELECT id FROM departments WHERE code='DES'").fetchone()["id"]
    response=client.post("/admin/courses",data={"department_id":department,"name":"Bachelor of Design","code":"BDes","duration_years":"2","total_semesters":"4","description":"Design"})
    assert response.status_code==200 and b"Course configuration saved" in response.data
    course=db.execute("SELECT id FROM courses WHERE code='BDES'").fetchone()["id"]
    year=db.execute("SELECT id FROM academic_years WHERE course_id=? AND year_number=1",(course,)).fetchone()["id"]
    options=client.get(f"/api/academic-options?department_id={department}&course_id={course}&academic_year_id={year}").get_json()
    assert len(options["academic_years"])==2 and [row["semester_number"] for row in options["semesters"]]==[1,2]
