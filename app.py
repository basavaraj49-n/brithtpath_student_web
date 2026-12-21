"""BrightPath: a beginner-friendly Flask learning analytics application."""
import sqlite3
import secrets
import hashlib
import re
import click
import smtplib
from email.message import EmailMessage
from datetime import datetime, timezone
from datetime import date
from functools import wraps
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash
from config import Config
from database import close_db, get_db, init_db
from analytics.performance import performance_label, recommendation_for, summarize_topics
from academic_migration import ensure_semesters

csrf = CSRFProtect()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    csrf.init_app(app)
    app.teardown_appcontext(close_db)

    with app.app_context():
        init_db()

    @app.before_request
    def load_user():
        user_id = session.get("user_id")
        g.user = get_db().execute("""SELECT u.*, c.name AS course_name, b.name AS branch_name,
            d.name AS department_name, sp.name AS specialization_name, ay.year_name AS academic_year_name,
            s.semester_name, s.semester_number
            FROM users u LEFT JOIN courses c ON c.id=u.course_id
            LEFT JOIN engineering_branches b ON b.id=u.branch_id
            LEFT JOIN departments d ON d.id=u.department_id
            LEFT JOIN specializations sp ON sp.id=u.specialization_id
            LEFT JOIN academic_years ay ON ay.id=u.current_academic_year_id
            LEFT JOIN semesters s ON s.id=u.current_semester_id WHERE u.id=?""", (user_id,)).fetchone() if user_id else None

    @app.context_processor
    def inject_user():
        return {"current_user": g.get("user")}

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.user:
                flash("Please sign in to continue.", "info")
                return redirect(url_for("login", next=request.path))
            return view(*args, **kwargs)
        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.user:
                flash("Please sign in with an admin account.", "info")
                return redirect(url_for("login"))
            if g.user["role"] != "admin":
                abort(403)
            return view(*args, **kwargs)
        return wrapped

    def topics_for_user(user_id):
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if user["course_id"]:
            if user["branch_id"]:
                sql = """SELECT t.id,t.name,t.description,t.guidance,s.name AS subject, a.percentage,a.submitted_at,a.correct_count,a.total_questions
                    FROM topics t JOIN subjects s ON s.id=t.subject_id
                    LEFT JOIN quiz_attempts a ON a.topic_id=t.id AND a.user_id=?
                    WHERE t.is_active=1 AND s.is_active=1 AND s.course_id=? AND s.branch_id=? AND s.semester_id=? AND (s.specialization_id IS NULL OR s.specialization_id=?)
                    ORDER BY t.id,a.submitted_at,a.id"""
                params = (user_id, user["course_id"], user["branch_id"], user["current_semester_id"], user["specialization_id"])
            else:
                sql = """SELECT t.id,t.name,t.description,t.guidance,s.name AS subject, a.percentage,a.submitted_at,a.correct_count,a.total_questions
                    FROM topics t JOIN subjects s ON s.id=t.subject_id
                    LEFT JOIN quiz_attempts a ON a.topic_id=t.id AND a.user_id=?
                    WHERE t.is_active=1 AND s.is_active=1 AND s.course_id=? AND s.branch_id IS NULL AND s.semester_id=? AND (s.specialization_id IS NULL OR s.specialization_id=?)
                    ORDER BY t.id,a.submitted_at,a.id"""
                params = (user_id, user["course_id"], user["current_semester_id"], user["specialization_id"])
            rows = db.execute(sql, params).fetchall()
        else:
            rows = db.execute("""SELECT t.id,t.name,t.description,t.guidance,s.name AS subject,a.percentage,a.submitted_at,a.correct_count,a.total_questions FROM topics t JOIN subjects s ON s.id=t.subject_id LEFT JOIN quiz_attempts a ON a.topic_id=t.id AND a.user_id=? ORDER BY t.id,a.submitted_at,a.id""", (user_id,)).fetchall()
        grouped = {}
        for row in rows:
            topic = grouped.setdefault(row["id"], {"id": row["id"], "name": row["name"], "subject": row["subject"], "description": row["description"], "guidance": row["guidance"], "attempts": []})
            if row["percentage"] is not None:
                topic["attempts"].append({"percentage": row["percentage"], "submitted_at": row["submitted_at"], "correct_count": row["correct_count"], "total_questions": row["total_questions"]})
        repeated = db.execute("""SELECT t.id,COUNT(*) AS repeated_mistakes FROM (
            SELECT a.topic_id,sa.question_id FROM student_answers sa JOIN quiz_attempts a ON a.id=sa.attempt_id
            WHERE a.user_id=? AND sa.is_correct=0 GROUP BY a.topic_id,sa.question_id HAVING COUNT(*)>1
            ) misses JOIN topics t ON t.id=misses.topic_id GROUP BY t.id""", (user_id,)).fetchall()
        repeated_by_topic={row["id"]:row["repeated_mistakes"] for row in repeated}
        for topic in grouped.values(): topic["repeated_mistakes"]=repeated_by_topic.get(topic["id"],0)
        return summarize_topics(list(grouped.values()))

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/about")
    def about():
        return render_template("about.html")

    @app.route("/contact", methods=["GET", "POST"])
    def contact():
        if request.method=="POST":
            name=request.form.get("full_name","").strip(); email=request.form.get("email","").strip().lower(); subject=request.form.get("subject","").strip(); message=request.form.get("message","").strip()
            if not name or len(name)>100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email) or len(email)>254 or not subject or len(subject)>150 or not message or len(message)>5000:
                flash("Check the name, email, subject, and message fields and try again.","error")
            else:
                get_db().execute("INSERT INTO contact_messages(full_name,email,subject,message) VALUES(?,?,?,?)",(name,email,subject,message)); get_db().commit(); flash("Your message has been sent to the BrightPath team.","success"); return redirect(url_for("contact"))
        return render_template("contact.html")

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method=="POST":
            email=request.form.get("email","").strip().lower()
            user=get_db().execute("SELECT id,email FROM users WHERE email=?",(email,)).fetchone() if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email) else None
            host=app.config.get("SMTP_HOST"); sender=app.config.get("MAIL_FROM"); base=app.config.get("PUBLIC_BASE_URL","").rstrip("/")
            if user and host and sender and base:
                token=secrets.token_urlsafe(32); token_hash=hashlib.sha256(token.encode()).hexdigest(); now=int(datetime.now(timezone.utc).timestamp())
                db=get_db(); db.execute("UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",(now,user["id"]))
                db.execute("INSERT INTO password_reset_tokens(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",(token_hash,user["id"],now+1800,now)); db.commit()
                link=f"{base}{url_for('reset_password',token=token)}"
                message=EmailMessage(); message["Subject"]="Reset your BrightPath password"; message["From"]=sender; message["To"]=user["email"]
                message.set_content(f"Use this link to reset your BrightPath password. It expires in 30 minutes.\n\n{link}\n\nIf you did not request this, ignore this email.")
                try:
                    with smtplib.SMTP(host,app.config.get("SMTP_PORT",587),timeout=10) as smtp:
                        smtp.starttls(); smtp.login(app.config.get("SMTP_USER", ""),app.config.get("SMTP_PASSWORD", "")); smtp.send_message(message)
                except (OSError,smtplib.SMTPException):
                    db.execute("UPDATE password_reset_tokens SET used_at=? WHERE token_hash=?",(now,token_hash)); db.commit()
            flash("If that account exists and recovery email is configured, a password reset link has been sent.","info")
            return redirect(url_for("forgot_password"))
        return render_template("forgot_password.html")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password(token):
        digest=hashlib.sha256(token.encode()).hexdigest(); now=int(datetime.now(timezone.utc).timestamp())
        reset=get_db().execute("SELECT user_id FROM password_reset_tokens WHERE token_hash=? AND used_at IS NULL AND expires_at>?",(digest,now)).fetchone()
        if not reset:
            flash("That reset link is invalid or has expired. Request a new link.","error")
            return redirect(url_for("forgot_password"))
        if request.method=="POST":
            password=request.form.get("password",""); confirm=request.form.get("confirm_password","")
            if len(password)<8: flash("Choose a password with at least 8 characters.","error")
            elif password!=confirm: flash("The passwords do not match.","error")
            else:
                db=get_db(); db.execute("UPDATE users SET password_hash=? WHERE id=?",(generate_password_hash(password),reset["user_id"])); db.execute("UPDATE password_reset_tokens SET used_at=? WHERE token_hash=?",(now,digest)); db.execute("UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",(now,reset["user_id"])); db.commit()
                flash("Your password has been updated. Please sign in.","success"); return redirect(url_for("login"))
        return render_template("reset_password.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("dashboard"))
        db = get_db()
        departments = db.execute("SELECT * FROM departments WHERE is_active=1 ORDER BY name").fetchall()
        if request.method == "POST":
            name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")
            department_id = request.form.get("department_id", type=int)
            course_id = request.form.get("course_id", type=int)
            specialization_id = request.form.get("specialization_id", type=int) or None
            admission_year = request.form.get("admission_year", type=int)
            academic_year_id = request.form.get("academic_year_id", type=int)
            semester_id = request.form.get("semester_id", type=int)
            department = db.execute("SELECT * FROM departments WHERE id=? AND is_active=1", (department_id,)).fetchone()
            course = db.execute("SELECT * FROM courses WHERE id=? AND department_id=? AND is_active=1", (course_id, department_id)).fetchone() if department else None
            branch = None
            semester = None
            specialization = db.execute("SELECT * FROM specializations WHERE id=? AND course_id=? AND is_active=1", (specialization_id, course_id)).fetchone() if course and specialization_id else None
            specialization_required = bool(course and db.execute("SELECT 1 FROM specializations WHERE course_id=? AND is_active=1 LIMIT 1", (course_id,)).fetchone())
            academic_year = db.execute("SELECT * FROM academic_years WHERE id=? AND course_id=? AND is_active=1", (academic_year_id, course_id)).fetchone() if course else None
            semester = db.execute("SELECT * FROM semesters WHERE id=? AND course_id=? AND academic_year_id=? AND is_active=1", (semester_id, course_id, academic_year_id)).fetchone() if academic_year else None
            branch_id = None
            if course and course["code"].upper() in {"BE", "BTECH"}:
                branch = db.execute("SELECT b.* FROM engineering_branches b JOIN specializations sp ON sp.course_id=b.course_id AND sp.code=b.code WHERE b.course_id=? AND sp.id=? AND b.is_active=1", (course_id, specialization_id)).fetchone() if specialization_id else None
                branch_id = branch["id"] if branch else None
                semester = db.execute("SELECT * FROM semesters WHERE id=? AND course_id=? AND branch_id IS ? AND academic_year_id=? AND is_active=1", (semester_id, course_id, branch_id, academic_year_id)).fetchone() if academic_year else None
            if not name or len(name) > 100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
                flash("Enter a name and a valid email address.", "error")
            elif len(password) < 8:
                flash("Choose a password with at least 8 characters.", "error")
            elif password != confirm:
                flash("The passwords do not match.", "error")
            elif not department or not course or not academic_year or not semester or not admission_year or not 1900 <= admission_year <= date.today().year or (specialization_required and not specialization) or (specialization_id and not specialization) or (course["code"].upper() in {"BE", "BTECH"} and not branch):
                flash("Select a valid department, course, specialization, year, and semester.", "error")
            else:
                try:
                    db.execute("INSERT INTO users(full_name,email,password_hash,department_id,course_id,branch_id,specialization_id,admission_year,current_academic_year_id,current_semester_id) VALUES(?,?,?,?,?,?,?,?,?,?)", (name, email, generate_password_hash(password), department_id, course_id, branch_id, specialization_id, admission_year, academic_year_id, semester_id))
                    db.commit()
                    user = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
                    session.clear()
                    session["user_id"] = user["id"]
                    flash("Welcome to BrightPath! Your account is ready.", "success")
                    return redirect(url_for("dashboard"))
                except sqlite3.IntegrityError:
                    flash("An account with that email already exists.", "error")
        return render_template("register.html", departments=departments, current_year=date.today().year)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                flash("You are signed in.", "success")
                destination = request.args.get("next", "")
                return redirect(destination if destination.startswith("/") and not destination.startswith("//") else url_for("dashboard"))
            flash("Email or password was not recognized.", "error")
        return render_template("login.html")

    @app.post("/logout")
    @login_required
    def logout():
        session.clear()
        flash("You have been signed out.", "info")
        return redirect(url_for("index"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        db = get_db()
        stats = db.execute("SELECT COUNT(*) AS attempts, AVG(percentage) AS average, COALESCE(SUM(total_questions),0) AS total_questions, COALESCE(SUM(correct_count),0) AS correct_count FROM quiz_attempts WHERE user_id=?", (g.user["id"],)).fetchone()
        topics = topics_for_user(g.user["id"])
        attempted = [topic for topic in topics if topic["latest"] is not None]
        recent = db.execute("""SELECT a.id,a.percentage,a.submitted_at,COALESCE(a.topic_name_snapshot,t.name) AS topic,COALESCE(a.subject_name_snapshot,s.name) AS subject
            FROM quiz_attempts a JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id
            WHERE a.user_id=? ORDER BY a.submitted_at DESC,a.id DESC LIMIT 5""", (g.user["id"],)).fetchall()
        if g.user["course_id"]:
            if g.user["branch_id"]:
                subjects = db.execute("SELECT s.*,COUNT(t.id) AS topic_count FROM subjects s LEFT JOIN topics t ON t.subject_id=s.id AND t.is_active=1 WHERE s.is_active=1 AND s.course_id=? AND s.branch_id=? AND s.semester_id=? AND (s.specialization_id IS NULL OR s.specialization_id=?) GROUP BY s.id", (g.user["course_id"],g.user["branch_id"],g.user["current_semester_id"],g.user["specialization_id"])).fetchall()
            else:
                subjects = db.execute("SELECT s.*,COUNT(t.id) AS topic_count FROM subjects s LEFT JOIN topics t ON t.subject_id=s.id AND t.is_active=1 WHERE s.is_active=1 AND s.course_id=? AND s.branch_id IS NULL AND s.semester_id=? AND (s.specialization_id IS NULL OR s.specialization_id=?) GROUP BY s.id", (g.user["course_id"],g.user["current_semester_id"],g.user["specialization_id"])).fetchall()
        else:
            subjects = db.execute("SELECT s.*,COUNT(t.id) AS topic_count FROM subjects s LEFT JOIN topics t ON t.subject_id=s.id GROUP BY s.id LIMIT 6").fetchall()
        strong = [item for item in attempted if item["status"] == "Strong"]
        weak = sorted((item for item in attempted if item["latest"] < 60), key=lambda item: item["latest"])
        return render_template("dashboard.html", stats=stats, topics=topics, attempted=attempted, recent=recent, subjects=subjects, strong=strong, weak=weak)

    @app.route("/subjects")
    @login_required
    def subjects():
        db = get_db()
        if g.user["course_id"]:
            if g.user["branch_id"]:
                items = db.execute("""SELECT s.*,COUNT(t.id) AS topic_count FROM subjects s LEFT JOIN topics t ON t.subject_id=s.id AND t.is_active=1
                    WHERE s.is_active=1 AND s.course_id=? AND s.branch_id=? AND s.semester_id=? AND (s.specialization_id IS NULL OR s.specialization_id=?) GROUP BY s.id ORDER BY s.name""",
                    (g.user["course_id"], g.user["branch_id"], g.user["current_semester_id"],g.user["specialization_id"])).fetchall()
            else:
                items = db.execute("""SELECT s.*,COUNT(t.id) AS topic_count FROM subjects s LEFT JOIN topics t ON t.subject_id=s.id AND t.is_active=1
                    WHERE s.is_active=1 AND s.course_id=? AND s.branch_id IS NULL AND s.semester_id=? AND (s.specialization_id IS NULL OR s.specialization_id=?) GROUP BY s.id ORDER BY s.name""",
                    (g.user["course_id"], g.user["current_semester_id"],g.user["specialization_id"])).fetchall()
        else:
            items = []
        return render_template("subjects.html", subjects=items)

    @app.route("/subjects/<slug>")
    @login_required
    def subject_detail(slug):
        db = get_db()
        subject = db.execute("SELECT * FROM subjects WHERE slug=? AND is_active=1", (slug,)).fetchone()
        if not subject:
            abort(404)
        if (subject["course_id"] != g.user["course_id"]
                or subject["branch_id"] != g.user["branch_id"]
                or subject["semester_id"] != g.user["current_semester_id"]
                or (subject["specialization_id"] is not None and subject["specialization_id"] != g.user["specialization_id"])):
            abort(403)
        topics = db.execute("""SELECT t.*,COUNT(q.id) AS question_count FROM topics t LEFT JOIN questions q ON q.topic_id=t.id AND q.is_active=1
            WHERE t.subject_id=? AND t.is_active=1 GROUP BY t.id ORDER BY t.id""", (subject["id"],)).fetchall()
        return render_template("topics.html", subject=subject, topics=topics)

    @app.route("/quiz/<int:topic_id>", methods=["GET", "POST"])
    @login_required
    def quiz(topic_id):
        db = get_db()
        topic = db.execute("SELECT t.*,s.name AS subject,s.slug AS subject_slug,s.id AS subject_id,s.course_id,s.branch_id,s.semester_id,s.specialization_id FROM topics t JOIN subjects s ON s.id=t.subject_id WHERE t.id=? AND t.is_active=1", (topic_id,)).fetchone()
        if not topic:
            abort(404)
        if (topic["course_id"] != g.user["course_id"]
                or topic["branch_id"] != g.user["branch_id"]
                or topic["semester_id"] != g.user["current_semester_id"]
                or (topic["specialization_id"] is not None and topic["specialization_id"] != g.user["specialization_id"])):
            abort(403)
        questions = db.execute("SELECT id,question_text,option_a,option_b,option_c,option_d FROM questions WHERE topic_id=? AND is_active=1 ORDER BY id", (topic_id,)).fetchall()
        if not questions:
            flash("This topic does not have any questions yet.", "info")
            return redirect(url_for("subject_detail", slug=topic["subject_slug"]))
        if request.method == "POST":
            expected_token = session.get(f"quiz_token_{topic_id}")
            submitted_token = request.form.get("attempt_token", "")
            if not expected_token or not secrets.compare_digest(expected_token, submitted_token):
                flash("That quiz attempt has expired or was already submitted. Start a new attempt.", "info")
                return redirect(url_for("subject_detail", slug=topic["subject_slug"]))
            answers = {str(q["id"]): request.form.get(f"answer_{q['id']}", "") for q in questions}
            if any(value not in {"a", "b", "c", "d"} for value in answers.values()):
                flash("Please answer every question before submitting.", "error")
                return render_template("quiz.html", topic=topic, questions=questions, form_answers=answers, attempt_token=expected_token)
            correct = 0
            token_hash = hashlib.sha256(submitted_token.encode("utf-8")).hexdigest()
            try:
                db.execute("INSERT INTO quiz_submission_tokens(token_hash,user_id,topic_id) VALUES(?,?,?)",
                           (token_hash, g.user["id"], topic_id))
            except sqlite3.IntegrityError:
                db.rollback()
                session.pop(f"quiz_token_{topic_id}", None)
                flash("This quiz was already submitted. Start a new attempt to try again.", "info")
                return redirect(url_for("subject_detail", slug=topic["subject"].lower().replace(" ", "-")))
            question_map = {str(q["id"]): q for q in db.execute("SELECT id,correct_answer FROM questions WHERE topic_id=? AND is_active=1", (topic_id,)).fetchall()}
            if set(answers) != set(question_map):
                abort(400)
            for qid, answer in answers.items():
                correct += answer == question_map[qid]["correct_answer"]
            percentage = round(correct * 100 / len(questions), 1)
            cursor = db.execute("INSERT INTO quiz_attempts(user_id,subject_id,topic_id,total_questions,correct_count,percentage,topic_name_snapshot,subject_name_snapshot) VALUES(?,?,?,?,?,?,?,?)",
                                (g.user["id"], topic["subject_id"], topic_id, len(questions), correct, percentage,topic["name"],topic["subject"]))
            attempt_id = cursor.lastrowid
            db.executemany("INSERT INTO student_answers(attempt_id,question_id,selected_answer,is_correct) VALUES(?,?,?,?)",
                           [(attempt_id, int(qid), answer, int(answer == question_map[qid]["correct_answer"])) for qid, answer in answers.items()])
            db.commit()
            session.pop(f"quiz_token_{topic_id}", None)
            return redirect(url_for("result", attempt_id=attempt_id))
        token = secrets.token_urlsafe(24)
        session[f"quiz_token_{topic_id}"] = token
        return render_template("quiz.html", topic=topic, questions=questions, form_answers={}, attempt_token=token)

    @app.route("/results/<int:attempt_id>")
    @login_required
    def result(attempt_id):
        db = get_db()
        attempt = db.execute("""SELECT a.*,COALESCE(a.topic_name_snapshot,t.name) AS topic,COALESCE(a.subject_name_snapshot,s.name) AS subject FROM quiz_attempts a
            JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id WHERE a.id=? AND a.user_id=?""", (attempt_id, g.user["id"])).fetchone()
        if not attempt:
            abort(404)
        answers = db.execute("""SELECT q.question_text,q.option_a,q.option_b,q.option_c,q.option_d,q.correct_answer,q.explanation,
            sa.selected_answer,sa.is_correct FROM student_answers sa JOIN questions q ON q.id=sa.question_id
            WHERE sa.attempt_id=? ORDER BY q.id""", (attempt_id,)).fetchall()
        topic_summary=next((item for item in topics_for_user(g.user["id"]) if item["id"]==attempt["topic_id"]),None)
        previous=db.execute("SELECT percentage,submitted_at FROM quiz_attempts WHERE user_id=? AND topic_id=? AND id<? ORDER BY id DESC LIMIT 1",(g.user["id"],attempt["topic_id"],attempt_id)).fetchone()
        return render_template("result.html", attempt=attempt, answers=answers, label=topic_summary["status"] if topic_summary else performance_label(attempt["percentage"]),topic_summary=topic_summary,previous=previous)

    @app.route("/progress")
    @login_required
    def progress():
        topics = topics_for_user(g.user["id"])
        history = get_db().execute("""SELECT a.id,a.percentage,a.correct_count,a.total_questions,a.submitted_at,COALESCE(a.topic_name_snapshot,t.name) AS topic,COALESCE(a.subject_name_snapshot,s.name) AS subject
            FROM quiz_attempts a JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id
            WHERE a.user_id=? ORDER BY a.submitted_at DESC,a.id DESC""", (g.user["id"],)).fetchall()
        return render_template("progress.html", topics=topics, history=history)

    @app.route("/analytics")
    @login_required
    def analytics():
        db=get_db(); course_id=g.user["course_id"]; branch_id=g.user["branch_id"]; spec_id=g.user["specialization_id"]
        year_id=request.args.get("academic_year_id",type=int); semester_id=request.args.get("semester_id",type=int); subject_id=request.args.get("subject_id",type=int)
        date_from=request.args.get("date_from",""); date_to=request.args.get("date_to","")
        years=db.execute("SELECT id,year_name FROM academic_years WHERE course_id=? AND is_active=1 ORDER BY year_number",(course_id,)).fetchall() if course_id else []
        semesters=db.execute("SELECT id,semester_name,academic_year_id FROM semesters WHERE course_id=? AND branch_id IS ? AND is_active=1 ORDER BY semester_number",(course_id,branch_id)).fetchall() if course_id else []
        subjects=db.execute("SELECT id,name FROM subjects WHERE course_id=? AND branch_id IS ? AND is_active=1 AND (specialization_id IS NULL OR specialization_id=?) ORDER BY name",(course_id,branch_id,spec_id)).fetchall() if course_id else []
        if year_id and not any(row["id"]==year_id for row in years): year_id=None
        if semester_id and not any(row["id"]==semester_id for row in semesters): semester_id=None
        if subject_id and not any(row["id"]==subject_id for row in subjects): subject_id=None
        for name,value in (("date_from",date_from),("date_to",date_to)):
            if value:
                try: date.fromisoformat(value)
                except ValueError:
                    if name=="date_from": date_from=""
                    else: date_to=""
        conditions=["a.user_id=?","s.course_id=?","s.branch_id IS ?","(s.specialization_id IS NULL OR s.specialization_id=?)"]
        params=[g.user["id"],course_id,branch_id,spec_id]
        if year_id: conditions.append("sem.academic_year_id=?"); params.append(year_id)
        if semester_id: conditions.append("s.semester_id=?"); params.append(semester_id)
        if subject_id: conditions.append("s.id=?"); params.append(subject_id)
        if date_from: conditions.append("substr(a.submitted_at,1,10)>=?"); params.append(date_from)
        if date_to: conditions.append("substr(a.submitted_at,1,10)<=?"); params.append(date_to)
        where=" AND ".join(conditions)
        history=db.execute(f"""SELECT a.id,a.percentage,a.correct_count,a.total_questions,a.submitted_at,COALESCE(a.topic_name_snapshot,t.name) AS topic,COALESCE(a.subject_name_snapshot,s.name) AS subject
            FROM quiz_attempts a JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id
            JOIN semesters sem ON sem.id=s.semester_id WHERE {where} ORDER BY a.submitted_at,a.id""",params).fetchall()
        subject_scores=db.execute(f"""SELECT s.name,ROUND(AVG(a.percentage),1) AS average,COUNT(*) AS attempts
            FROM quiz_attempts a JOIN subjects s ON s.id=a.subject_id JOIN semesters sem ON sem.id=s.semester_id
            WHERE {where} GROUP BY s.id ORDER BY s.name""",params).fetchall()
        topic_scores=db.execute(f"""SELECT t.name,ROUND(AVG(a.percentage),1) AS average,COUNT(*) AS attempts
            FROM quiz_attempts a JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id JOIN semesters sem ON sem.id=s.semester_id
            WHERE {where} GROUP BY t.id ORDER BY t.name""",params).fetchall()
        return render_template("analytics.html",history=history,subject_scores=subject_scores,topic_scores=topic_scores,years=years,semesters=semesters,subjects=subjects,filters={"academic_year_id":year_id,"semester_id":semester_id,"subject_id":subject_id,"date_from":date_from,"date_to":date_to})

    @app.route("/recommendations")
    @login_required
    def recommendations():
        topics = topics_for_user(g.user["id"])
        attempted = [item for item in topics if item["latest"] is not None]
        recs = [recommendation_for(item) for item in sorted(attempted, key=lambda x: x["latest"]) ]
        return render_template("recommendations.html", recommendations=recs, unattempted=[item for item in topics if item["latest"] is None])

    @app.route("/learning-gaps")
    @login_required
    def learning_gaps():
        topics=topics_for_user(g.user["id"])
        gaps=sorted((topic for topic in topics if topic["latest"] is not None and topic["latest"]<60),key=lambda item:item["latest"])
        return render_template("learning_gaps.html",gaps=gaps)

    @app.route("/admin", methods=["GET", "POST"])
    @admin_required
    def admin():
        db = get_db()
        if request.method == "POST":
            if request.form.get("action")=="toggle":
                db.execute("UPDATE questions SET is_active=1-is_active WHERE id=?",(request.form.get("id",type=int),)); db.commit(); flash("Question availability updated.","success"); return redirect(url_for("admin"))
            topic = db.execute("SELECT id,subject_id FROM topics WHERE id=?", (request.form.get("topic_id", type=int),)).fetchone()
            question_id=request.form.get("id",type=int)
            text = request.form.get("question_text", "").strip()
            options = [request.form.get(f"option_{letter}", "").strip() for letter in "abcd"]
            correct = request.form.get("correct_answer", "")
            difficulty = request.form.get("difficulty", "")
            explanation = request.form.get("explanation", "").strip()
            if not topic or not text or any(not option for option in options) or correct not in {"a", "b", "c", "d"} or difficulty not in {"Beginner", "Intermediate", "Advanced"} or not explanation:
                flash("Complete each question field with a valid topic and answer.", "error")
            else:
                if question_id:
                    has_history=db.execute("SELECT 1 FROM student_answers WHERE question_id=? LIMIT 1",(question_id,)).fetchone()
                    if has_history:
                        flash("This question appears in saved results. Deactivate it and add a new question to preserve history.","error")
                        return redirect(url_for("admin"))
                    db.execute("""UPDATE questions SET subject_id=?,topic_id=?,question_text=?,option_a=?,option_b=?,option_c=?,option_d=?,correct_answer=?,difficulty=?,explanation=? WHERE id=?""", (topic["subject_id"], topic["id"], text, *options, correct, difficulty, explanation,question_id))
                else:
                    db.execute("""INSERT INTO questions(subject_id,topic_id,question_text,option_a,option_b,option_c,option_d,correct_answer,difficulty,explanation)
                        VALUES(?,?,?,?,?,?,?,?,?,?)""", (topic["subject_id"], topic["id"], text, *options, correct, difficulty, explanation))
                db.commit()
                flash("Question saved to the bank.", "success")
                return redirect(url_for("admin"))
        topics = db.execute("SELECT t.id,t.name,s.name AS subject,c.code,b.name AS branch FROM topics t JOIN subjects s ON s.id=t.subject_id LEFT JOIN courses c ON c.id=s.course_id LEFT JOIN engineering_branches b ON b.id=s.branch_id WHERE t.is_active=1 AND s.is_active=1 ORDER BY c.code,b.name,s.name,t.name").fetchall()
        questions = db.execute("""SELECT q.id,q.question_text,q.difficulty,q.is_active,t.name AS topic,s.name AS subject,
            (SELECT COUNT(*) FROM student_answers sa WHERE sa.question_id=q.id) AS answer_count FROM questions q
            JOIN topics t ON t.id=q.topic_id JOIN subjects s ON s.id=q.subject_id ORDER BY q.id DESC LIMIT 50""").fetchall()
        editing=db.execute("SELECT * FROM questions WHERE id=?",(request.args.get("edit",type=int),)).fetchone() if request.args.get("edit",type=int) else None
        counts={"students":db.execute("SELECT COUNT(*) FROM users WHERE role='student'").fetchone()[0],
            "departments":db.execute("SELECT COUNT(*) FROM departments WHERE is_active=1").fetchone()[0],
            "courses":db.execute("SELECT COUNT(*) FROM courses WHERE is_active=1").fetchone()[0],
            "branches":db.execute("SELECT COUNT(*) FROM engineering_branches WHERE is_active=1").fetchone()[0],
            "subjects":db.execute("SELECT COUNT(*) FROM subjects WHERE is_active=1").fetchone()[0],
            "topics":db.execute("SELECT COUNT(*) FROM topics WHERE is_active=1").fetchone()[0],
            "questions":db.execute("SELECT COUNT(*) FROM questions WHERE is_active=1").fetchone()[0],
            "attempts":db.execute("SELECT COUNT(*) FROM quiz_attempts").fetchone()[0]}
        return render_template("admin.html", topics=topics, questions=questions, counts=counts,editing=editing)

    @app.route("/admin/courses", methods=["GET", "POST"])
    @admin_required
    def admin_courses():
        db = get_db()
        if request.method == "POST":
            action = request.form.get("action")
            if action == "toggle":
                db.execute("UPDATE courses SET is_active=CASE is_active WHEN 1 THEN 0 ELSE 1 END WHERE id=?", (request.form.get("id", type=int),))
            else:
                cid = request.form.get("id", type=int)
                name = request.form.get("name", "").strip(); code = request.form.get("code", "").strip().upper()
                duration = request.form.get("duration_years", type=int); total = request.form.get("total_semesters", type=int)
                desc = request.form.get("description", "").strip(); department_id=request.form.get("department_id",type=int)
                department=db.execute("SELECT id FROM departments WHERE id=? AND is_active=1",(department_id,)).fetchone()
                if name and code and duration and total and 1<=duration<=10 and 1<=total<=20 and department:
                    if cid:
                        db.execute("UPDATE courses SET name=?,code=?,description=?,duration_years=?,total_semesters=?,department_id=? WHERE id=?", (name,code,desc,duration,total,department_id,cid))
                    else:
                        db.execute("INSERT INTO courses(name,code,description,duration_years,total_semesters,department_id) VALUES(?,?,?,?,?,?)", (name,code,desc,duration,total,department_id))
                        cid = db.execute("SELECT id FROM courses WHERE code=?", (code,)).fetchone()["id"]
                    ensure_semesters(db, cid, None, total)
                    db.execute("UPDATE courses SET duration_years=?,total_semesters=? WHERE id=?",(duration,total,cid))
                    for year_number in range(1,duration+1):
                        db.execute("INSERT OR IGNORE INTO academic_years(course_id,year_number,year_name) VALUES(?,?,?)",(cid,year_number,f"Year {year_number}"))
                    year_ids={r["year_number"]:r["id"] for r in db.execute("SELECT id,year_number FROM academic_years WHERE course_id=? AND is_active=1",(cid,))}
                    for semester in db.execute("SELECT id,semester_number FROM semesters WHERE course_id=? AND branch_id IS NULL",(cid,)).fetchall():
                        year_number=min(duration,max(1,(semester["semester_number"]+1)//2))
                        db.execute("UPDATE semesters SET academic_year_id=? WHERE id=?",(year_ids[year_number],semester["id"]))
                    for branch in db.execute("SELECT id FROM engineering_branches WHERE course_id=?",(cid,)).fetchall():
                        db.execute("UPDATE engineering_branches SET total_semesters=? WHERE id=?",(total,branch["id"]))
                        ensure_semesters(db,cid,branch["id"],total)
                        for semester in db.execute("SELECT id,semester_number FROM semesters WHERE course_id=? AND branch_id=?",(cid,branch["id"])).fetchall():
                            year_number=min(duration,max(1,(semester["semester_number"]+1)//2))
                            db.execute("UPDATE semesters SET academic_year_id=? WHERE id=?",(year_ids[year_number],semester["id"]))
            db.commit(); flash("Course configuration saved.", "success")
        return render_template("admin_academic.html", section="Courses", courses=db.execute("SELECT c.*,d.name AS department_name FROM courses c LEFT JOIN departments d ON d.id=c.department_id ORDER BY c.id").fetchall(), departments=db.execute("SELECT * FROM departments WHERE is_active=1 ORDER BY name").fetchall(), branches=[], semesters=[], subjects=[], topics=[], years=[], specializations=[])

    @app.route("/admin/departments", methods=["GET", "POST"])
    @admin_required
    def admin_departments():
        db=get_db()
        if request.method=="POST":
            if request.form.get("action")=="toggle":
                db.execute("UPDATE departments SET is_active=1-is_active WHERE id=?",(request.form.get("id",type=int),))
            else:
                name=request.form.get("name","").strip(); code=request.form.get("code","").strip().upper(); desc=request.form.get("description","").strip()
                if name and code: db.execute("INSERT INTO departments(name,code,description) VALUES(?,?,?)",(name,code,desc))
                else: flash("Enter a department name and code.","error"); return redirect(url_for("admin_departments"))
            db.commit(); flash("Department saved.","success")
        return render_template("admin_academic.html",section="Departments",departments=db.execute("SELECT * FROM departments ORDER BY name").fetchall(),courses=[],branches=[],semesters=[],subjects=[],topics=[],years=[],specializations=[])

    @app.route("/admin/specializations", methods=["GET", "POST"])
    @admin_required
    def admin_specializations():
        db=get_db()
        if request.method=="POST":
            if request.form.get("action")=="toggle": db.execute("UPDATE specializations SET is_active=1-is_active WHERE id=?",(request.form.get("id",type=int),))
            else:
                course_id=request.form.get("course_id",type=int); name=request.form.get("name","").strip(); code=request.form.get("code","").strip().upper(); desc=request.form.get("description","").strip()
                if course_id and name and code: db.execute("INSERT INTO specializations(course_id,name,code,description) VALUES(?,?,?,?)",(course_id,name,code,desc))
                else: flash("Select a course and enter a specialization name and code.","error"); return redirect(url_for("admin_specializations"))
            db.commit(); flash("Specialization saved.","success")
        courses=db.execute("SELECT c.*,d.name AS department_name FROM courses c LEFT JOIN departments d ON d.id=c.department_id WHERE c.is_active=1 ORDER BY c.name").fetchall()
        specializations=db.execute("SELECT sp.*,c.name AS course_name FROM specializations sp JOIN courses c ON c.id=sp.course_id ORDER BY c.name,sp.name").fetchall()
        return render_template("admin_academic.html",section="Specializations",courses=courses,specializations=specializations,departments=[],branches=[],semesters=[],subjects=[],topics=[],years=[])

    @app.route("/admin/academic-years", methods=["GET", "POST"])
    @admin_required
    def admin_years():
        db=get_db()
        if request.method=="POST":
            course_id=request.form.get("course_id",type=int); number=request.form.get("year_number",type=int); name=request.form.get("year_name","").strip()
            if course_id and number and name: db.execute("INSERT INTO academic_years(course_id,year_number,year_name) VALUES(?,?,?) ON CONFLICT(course_id,year_number) DO UPDATE SET year_name=excluded.year_name,is_active=1",(course_id,number,name)); db.commit(); flash("Academic year saved.","success")
            else: flash("Select a course and enter the year number and name.","error")
        years=db.execute("SELECT ay.*,c.name AS course_name FROM academic_years ay JOIN courses c ON c.id=ay.course_id ORDER BY c.name,ay.year_number").fetchall()
        return render_template("admin_academic.html",section="Academic Years",courses=db.execute("SELECT * FROM courses WHERE is_active=1 ORDER BY name").fetchall(),years=years,departments=[],branches=[],semesters=[],subjects=[],topics=[],specializations=[])

    @app.route("/admin/branches", methods=["GET", "POST"])
    @admin_required
    def admin_branches():
        db = get_db(); course_id = request.args.get("course_id", type=int)
        if request.method == "POST":
            bid = request.form.get("id", type=int); cid = request.form.get("course_id", type=int)
            if request.form.get("action") == "toggle":
                db.execute("UPDATE engineering_branches SET is_active=CASE is_active WHEN 1 THEN 0 ELSE 1 END WHERE id=?", (bid,))
                branch=db.execute("SELECT course_id,code,is_active FROM engineering_branches WHERE id=?",(bid,)).fetchone()
                if branch: db.execute("UPDATE specializations SET is_active=? WHERE course_id=? AND code=?",(branch["is_active"],branch["course_id"],branch["code"]))
            else:
                name=request.form.get("name", "").strip(); code=request.form.get("code", "").strip().upper(); desc=request.form.get("description", "").strip()
                old=db.execute("SELECT course_id,code FROM engineering_branches WHERE id=?",(bid,)).fetchone() if bid else None
                if bid and name and code:
                    cid=old["course_id"]
                    db.execute("UPDATE engineering_branches SET name=?,code=?,description=? WHERE id=?", (name,code,desc,bid))
                elif cid and name and code:
                    db.execute("INSERT INTO engineering_branches(course_id,name,code,description) VALUES(?,?,?,?)", (cid,name,code,desc)); bid=db.execute("SELECT id FROM engineering_branches WHERE course_id=? AND code=?",(cid,code)).fetchone()["id"]
                    course=db.execute("SELECT total_semesters FROM courses WHERE id=?",(cid,)).fetchone()
                    if course: ensure_semesters(db,cid,bid,course["total_semesters"])
                if bid and name and code:
                    db.execute("INSERT INTO specializations(course_id,name,code,description,is_active) VALUES(?,?,?,?,1) ON CONFLICT(course_id,code) DO UPDATE SET name=excluded.name,description=excluded.description,is_active=1",(cid,name,code,desc))
                    if old and old["code"]!=code: db.execute("UPDATE specializations SET is_active=0 WHERE course_id=? AND code=?",(cid,old["code"]))
                    course=db.execute("SELECT duration_years FROM courses WHERE id=?",(cid,)).fetchone()
                    for sem in db.execute("SELECT id,semester_number FROM semesters WHERE course_id=? AND branch_id=?",(cid,bid)).fetchall():
                        year_number=min(course["duration_years"],max(1,(sem["semester_number"]+1)//2))
                        year=db.execute("SELECT id FROM academic_years WHERE course_id=? AND year_number=?",(cid,year_number)).fetchone()
                        if year: db.execute("UPDATE semesters SET academic_year_id=? WHERE id=?",(year["id"],sem["id"]))
                elif name or code: flash("Choose an engineering course and enter a branch name and code.","error")
            db.commit(); flash("Engineering branch saved.", "success")
        courses=db.execute("SELECT c.* FROM courses c LEFT JOIN departments d ON d.id=c.department_id WHERE (d.code='ENG' OR upper(c.code) IN ('BE','BTECH')) AND c.is_active=1 ORDER BY c.name").fetchall()
        branches=db.execute("SELECT b.*,c.name AS course_name FROM engineering_branches b JOIN courses c ON c.id=b.course_id ORDER BY b.name").fetchall()
        return render_template("admin_academic.html", section="Branches", courses=courses, branches=branches, semesters=[], subjects=[], topics=[],years=[],specializations=[],departments=[])

    @app.route("/admin/semesters", methods=["GET", "POST"])
    @admin_required
    def admin_semesters():
        db=get_db()
        if request.method=="POST":
            sid=request.form.get("id",type=int)
            if request.form.get("action") == "toggle": db.execute("UPDATE semesters SET is_active=CASE is_active WHEN 1 THEN 0 ELSE 1 END WHERE id=?",(sid,))
            elif sid:
                db.execute("UPDATE semesters SET semester_name=? WHERE id=?",(request.form.get("semester_name","Semester").strip(),sid))
            else:
                cid=request.form.get("course_id",type=int); bid=request.form.get("branch_id",type=int) or None; number=request.form.get("semester_number",type=int); year_id=request.form.get("academic_year_id",type=int); name=request.form.get("semester_name","").strip()
                course=db.execute("SELECT id FROM courses WHERE id=? AND is_active=1",(cid,)).fetchone()
                year=db.execute("SELECT id FROM academic_years WHERE id=? AND course_id=? AND is_active=1",(year_id,cid)).fetchone() if course else None
                branch=db.execute("SELECT id FROM engineering_branches WHERE id=? AND course_id=? AND is_active=1",(bid,cid)).fetchone() if bid and course else None
                if course and year and number and name and (bid is None or branch):
                    db.execute("INSERT OR IGNORE INTO semesters(course_id,branch_id,semester_number,semester_name,academic_year_id) VALUES(?,?,?,?,?)",(cid,bid,number,name,year_id))
                else: flash("Choose a matching course, academic year, and branch.","error")
            db.commit(); flash("Semester saved.","success")
        courses=db.execute("SELECT * FROM courses WHERE is_active=1 ORDER BY name").fetchall(); branches=db.execute("SELECT * FROM engineering_branches WHERE is_active=1 ORDER BY name").fetchall(); semesters=db.execute("SELECT sem.*,c.name AS course_name,b.name AS branch_name FROM semesters sem JOIN courses c ON c.id=sem.course_id LEFT JOIN engineering_branches b ON b.id=sem.branch_id ORDER BY c.name,sem.semester_number").fetchall()
        years=db.execute("SELECT ay.*,c.name AS course_name FROM academic_years ay JOIN courses c ON c.id=ay.course_id WHERE ay.is_active=1 ORDER BY c.name,ay.year_number").fetchall()
        return render_template("admin_academic.html",section="Semesters",courses=courses,branches=branches,semesters=semesters,subjects=[],topics=[],years=years,departments=[],specializations=[])

    @app.route("/admin/subjects", methods=["GET", "POST"])
    @admin_required
    def admin_subjects():
        db=get_db()
        if request.method=="POST":
            sid=request.form.get("id",type=int)
            if request.form.get("action")=="toggle": db.execute("UPDATE subjects SET is_active=CASE is_active WHEN 1 THEN 0 ELSE 1 END WHERE id=?",(sid,))
            else:
                cid=request.form.get("course_id",type=int); bid=request.form.get("branch_id",type=int) or None; semid=request.form.get("semester_id",type=int); specid=request.form.get("specialization_id",type=int) or None; name=request.form.get("name","").strip(); desc=request.form.get("description","").strip(); slug=request.form.get("slug",name.lower().replace(" ","-"))
                course=db.execute("SELECT id FROM courses WHERE id=? AND is_active=1",(cid,)).fetchone()
                sem=db.execute("SELECT id,branch_id FROM semesters WHERE id=? AND course_id=? AND is_active=1",(semid,cid)).fetchone() if course else None
                spec=db.execute("SELECT id,code FROM specializations WHERE id=? AND course_id=? AND is_active=1",(specid,cid)).fetchone() if specid and course else None
                branch=db.execute("SELECT id,code FROM engineering_branches WHERE id=? AND course_id=? AND is_active=1",(bid,cid)).fetchone() if bid and course else None
                spec_branch=db.execute("SELECT id FROM engineering_branches WHERE course_id=? AND code=? AND is_active=1",(cid,spec["code"])).fetchone() if spec else None
                valid_path=bool(course and sem and ((bid is None and sem["branch_id"] is None) or (branch and sem["branch_id"]==bid)) and (not specid or spec) and (not branch or not spec or branch["code"]==spec["code"]) and (not spec_branch or (branch and branch["id"]==spec_branch["id"])))
                if valid_path and name:
                    if sid: db.execute("UPDATE subjects SET course_id=?,branch_id=?,semester_id=?,specialization_id=?,name=?,slug=?,description=? WHERE id=?",(cid,bid,semid,specid,name,slug,desc,sid))
                    else: db.execute("INSERT INTO subjects(course_id,branch_id,semester_id,specialization_id,name,slug,description,is_active) VALUES(?,?,?,?,?,?,?,1)",(cid,bid,semid,specid,name,slug,desc))
                else: flash("Choose a valid course, branch, specialization, and semester combination.","error")
            db.commit(); flash("Subject saved.","success")
        courses=db.execute("SELECT * FROM courses WHERE is_active=1 ORDER BY name").fetchall(); branches=db.execute("SELECT b.*,c.name AS course_name FROM engineering_branches b JOIN courses c ON c.id=b.course_id WHERE b.is_active=1 ORDER BY b.name").fetchall(); semesters=db.execute("SELECT sem.*,c.name AS course_name FROM semesters sem JOIN courses c ON c.id=sem.course_id WHERE sem.is_active=1 ORDER BY c.name,sem.semester_number").fetchall(); subjects=db.execute("SELECT s.*,c.name AS course_name,b.name AS branch_name,sem.semester_name FROM subjects s LEFT JOIN courses c ON c.id=s.course_id LEFT JOIN engineering_branches b ON b.id=s.branch_id LEFT JOIN semesters sem ON sem.id=s.semester_id ORDER BY s.id DESC").fetchall()
        specializations=db.execute("SELECT * FROM specializations WHERE is_active=1 ORDER BY name").fetchall()
        return render_template("admin_academic.html",section="Subjects",courses=courses,branches=branches,semesters=semesters,subjects=subjects,topics=[],years=[],departments=[],specializations=specializations)

    @app.route("/admin/topics", methods=["GET", "POST"])
    @admin_required
    def admin_topics():
        db=get_db()
        if request.method=="POST":
            tid=request.form.get("id",type=int)
            if request.form.get("action")=="toggle": db.execute("UPDATE topics SET is_active=CASE is_active WHEN 1 THEN 0 ELSE 1 END WHERE id=?",(tid,))
            else:
                sid=request.form.get("subject_id",type=int); name=request.form.get("name","").strip(); slug=request.form.get("slug",name.lower().replace(" ","-")); desc=request.form.get("description","").strip(); guidance=request.form.get("guidance","").replace("\n","|").strip()
                if tid: db.execute("UPDATE topics SET name=?,slug=?,description=?,guidance=? WHERE id=?",(name,slug,desc,guidance,tid))
                elif sid and name: db.execute("INSERT INTO topics(subject_id,name,slug,description,guidance,is_active) VALUES(?,?,?,?,?,1)",(sid,name,slug,desc,guidance))
            db.commit(); flash("Topic saved.","success")
        subjects=db.execute("SELECT s.id,s.name,c.name AS course_name,b.name AS branch_name FROM subjects s LEFT JOIN courses c ON c.id=s.course_id LEFT JOIN engineering_branches b ON b.id=s.branch_id WHERE s.is_active=1 ORDER BY s.name").fetchall(); topics=db.execute("SELECT t.*,s.name AS subject_name FROM topics t JOIN subjects s ON s.id=t.subject_id ORDER BY t.id DESC").fetchall()
        return render_template("admin_academic.html",section="Topics",courses=[],branches=[],semesters=[],subjects=subjects,topics=topics,years=[],departments=[],specializations=[])

    @app.route("/admin/students")
    @admin_required
    def admin_students():
        db=get_db(); students=db.execute("""SELECT u.*,c.name AS course_name,b.name AS branch_name,sem.semester_name,d.name AS department_name,sp.name AS specialization_name,
            (SELECT COUNT(*) FROM quiz_attempts a WHERE a.user_id=u.id) AS attempts,
            (SELECT ROUND(AVG(a.percentage),1) FROM quiz_attempts a WHERE a.user_id=u.id) AS average
            FROM users u LEFT JOIN courses c ON c.id=u.course_id LEFT JOIN engineering_branches b ON b.id=u.branch_id LEFT JOIN semesters sem ON sem.id=u.current_semester_id LEFT JOIN departments d ON d.id=u.department_id LEFT JOIN specializations sp ON sp.id=u.specialization_id WHERE u.role='student' ORDER BY u.id DESC""").fetchall()
        return render_template("admin_academic.html",section="Students",courses=[],branches=[],semesters=[],subjects=[],topics=[],students=students,years=[],departments=[],specializations=[])

    @app.route("/admin/quiz-history")
    @admin_required
    def admin_quiz_history():
        db=get_db(); attempts=db.execute("""SELECT a.*,u.full_name,u.email,COALESCE(a.topic_name_snapshot,t.name) AS topic,COALESCE(a.subject_name_snapshot,s.name) AS subject
            FROM quiz_attempts a JOIN users u ON u.id=a.user_id JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id
            ORDER BY a.submitted_at DESC,a.id DESC LIMIT 500""").fetchall()
        return render_template("admin_academic.html",section="Quiz History",courses=[],branches=[],semesters=[],subjects=[],topics=[],attempts=attempts,years=[],departments=[],specializations=[])

    @app.route("/admin/messages", methods=["GET", "POST"])
    @admin_required
    def admin_messages():
        db=get_db()
        if request.method=="POST":
            status=request.form.get("status"); message_id=request.form.get("id",type=int)
            if status in {"new","read","closed"} and message_id: db.execute("UPDATE contact_messages SET status=? WHERE id=?",(status,message_id)); db.commit(); flash("Message status updated.","success")
        messages=db.execute("SELECT * FROM contact_messages ORDER BY submitted_at DESC,id DESC").fetchall()
        return render_template("admin_messages.html",messages=messages)

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("404.html", message="You do not have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html", message="We couldn't find that page."), 404

    @app.route("/api/academic-options")
    def academic_options():
        db=get_db(); department_id=request.args.get("department_id",type=int); course_id=request.args.get("course_id",type=int); specialization_id=request.args.get("specialization_id",type=int); year_id=request.args.get("academic_year_id",type=int)
        courses=db.execute("SELECT id,name,code,duration_years,total_semesters FROM courses WHERE department_id=? AND is_active=1 ORDER BY name",(department_id,)).fetchall() if department_id else []
        course=db.execute("SELECT id FROM courses WHERE id=? AND department_id=? AND is_active=1",(course_id,department_id)).fetchone() if course_id and department_id else None
        specializations=db.execute("SELECT id,name,code FROM specializations WHERE course_id=? AND is_active=1 ORDER BY name",(course_id,)).fetchall() if course else []
        years=db.execute("SELECT id,year_number,year_name FROM academic_years WHERE course_id=? AND is_active=1 ORDER BY year_number",(course_id,)).fetchall() if course else []
        specialization=db.execute("SELECT id,code FROM specializations WHERE id=? AND course_id=? AND is_active=1",(specialization_id,course_id)).fetchone() if specialization_id and course else None
        academic_year=db.execute("SELECT id FROM academic_years WHERE id=? AND course_id=? AND is_active=1",(year_id,course_id)).fetchone() if year_id and course else None
        branch_id=None
        if course and course["id"] and specialization:
            course_code=db.execute("SELECT upper(code) AS code FROM courses WHERE id=?",(course_id,)).fetchone()["code"]
            if course_code in {"BE","BTECH"}:
                branch=db.execute("SELECT id FROM engineering_branches WHERE course_id=? AND code=? AND is_active=1",(course_id,specialization["code"])).fetchone()
                branch_id=branch["id"] if branch else -1
        semesters=db.execute("SELECT id,semester_number,semester_name FROM semesters WHERE course_id=? AND academic_year_id=? AND branch_id IS ? AND is_active=1 ORDER BY semester_number",(course_id,year_id,branch_id)).fetchall() if academic_year and (specialization or not specializations) else []
        return {"courses":[dict(row) for row in courses],"specializations":[dict(row) for row in specializations],"academic_years":[dict(row) for row in years],"semesters":[dict(row) for row in semesters]}

    @app.route("/profile", methods=["GET","POST"])
    @login_required
    def profile():
        if request.method=="POST":
            db=get_db(); action=request.form.get("action")
            if action=="details":
                name=request.form.get("full_name","").strip(); email=request.form.get("email","").strip().lower()
                if not name or len(name)>100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email) or len(email)>254:
                    flash("Enter a valid name and email address.","error")
                else:
                    try:
                        db.execute("UPDATE users SET full_name=?,email=? WHERE id=?",(name,email,g.user["id"])); db.commit(); flash("Profile details updated.","success")
                    except sqlite3.IntegrityError: flash("That email is already linked to another account.","error")
            elif action=="password":
                current=request.form.get("current_password",""); password=request.form.get("password",""); confirm=request.form.get("confirm_password","")
                user=db.execute("SELECT password_hash FROM users WHERE id=?",(g.user["id"],)).fetchone()
                if not check_password_hash(user["password_hash"],current): flash("Current password was not recognized.","error")
                elif len(password)<8: flash("Choose a password with at least 8 characters.","error")
                elif password!=confirm: flash("The passwords do not match.","error")
                else: db.execute("UPDATE users SET password_hash=? WHERE id=?",(generate_password_hash(password),g.user["id"])); db.commit(); flash("Password updated.","success")
            return redirect(url_for("profile"))
        return render_template("profile.html",user=g.user)

    @app.cli.command("create-admin")
    def create_admin_command():
        """Create an administrator account from the trusted local terminal."""
        name=click.prompt("Administrator full name").strip()
        email=click.prompt("Administrator email").strip().lower()
        password=click.prompt("Administrator password",hide_input=True,confirmation_prompt=True)
        if not name or len(name)>100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email) or len(email)>254 or len(password)<8:
            raise click.ClickException("Enter a valid name and email, and a password with at least 8 characters.")
        try:
            get_db().execute("INSERT INTO users(full_name,email,password_hash,role) VALUES(?,?,?,'admin')",(name,email,generate_password_hash(password)))
            get_db().commit()
        except sqlite3.IntegrityError as error:
            raise click.ClickException("An account with that email already exists.") from error
        click.echo("Administrator account created.")

    return app

app = create_app()
if __name__ == "__main__":
    app.run(debug=True)
