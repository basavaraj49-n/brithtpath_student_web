
import sqlite3

connection = sqlite3.connect("instance/brightpath.db")
cursor = connection.cursor()

# Display registered students
print("\n===== REGISTERED STUDENTS =====")

cursor.execute("""
    SELECT id, full_name, email, role, created_at
    FROM users
""")

for student in cursor.fetchall():
    print(student)

# Display available subjects
print("\n===== SUBJECTS =====")

cursor.execute("SELECT id, name, slug FROM subjects")

for subject in cursor.fetchall():
    print(subject)

# Display quiz results
print("\n===== QUIZ RESULTS =====")

cursor.execute("""
    SELECT id, user_id, topic_id, total_questions,
           correct_count, percentage, submitted_at
    FROM quiz_attempts
""")

for result in cursor.fetchall():
    print(result)

connection.close()
