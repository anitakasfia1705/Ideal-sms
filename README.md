# School Management System (Django)

Case study: **Ideal School and College, Motijheel, Dhaka** (school name and address are
editable in *Academic setup > School profile*). All students, teachers, phone numbers,
marks and attendance in the bundled database are **fictional demo data**.

## Run it

Needs Python 3.10 or newer.

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/ . The included `db.sqlite3` already holds the demo data.

| Role    | Username | Password       | Can enter                                   |
|---------|----------|----------------|---------------------------------------------|
| Admin   | admin    | admin12345     | everything                                  |
| Teacher | t001     | teacher12345   | attendance of Class 6 - A, Mathematics marks of all A sections |
| Student | 20260005 | student12345   | own portal                                  |

Teachers t001 to t014 share one demo password, and so do all students (they sign in with their student ID).
These logins are listed only here, not on the sign-in page. Change them before any real use (see *Admin password*).
To rebuild the demo data: `python manage.py seed_demo --reset`. **This deletes all school data.** Back up first.

Updating an older copy: replace the code but keep your own `db.sqlite3` and `media` folder, run
`pip install -r requirements.txt` and `python manage.py migrate`, then set the teachers under *Assignments*.
Until that is done, only administrators can enter marks.

## Modules

1. **Admin management** - login/logout, role-based access (admin vs teacher), dashboard with
   student/teacher counts, today's attendance, class strength, 7-day attendance trend.
2. **Student management** - registration (auto student ID, roll uniqueness per section),
   information update, profile with attendance summary and results, search/filter, delete.
3. **Teacher management** - registration (auto employee ID + login account), update,
   activate/deactivate, detail page, class-teacher assignment.
4. **Attendance** - per class and date; Present / Absent / Late; one-click "all present";
   edit past days; date range report with percentages; no future dates; weekend warning (Fri/Sat).
5. **Examination and result** - exams, subject-wise marks entry with validation, GPA-5 grade
   calculation, class result sheet with merit position, printable student result card.

6. **Student portal** - each student sees only their own attendance, results, notices and questions.
7. **Notices** - admins post and pin notices; students see them and the assistant answers from them.
8. **School assistant (chatbot)** - on the student portal and the login page.
9. **Teaching assignments** - class teacher and subject teachers of every section, on one page.
10. **Student sign-up** - online sign-up, approved by the office.
11. **Change history** - who changed what and when, with the old and the new value. Read-only.
12. **Backup and restore** - daily automatic backup, manual backup, download, and restore.

### How the assistant works
`sms/chatbot.py` matches keywords in English, Bangla and Banglish and answers from the database: notices,
exams, holidays, subjects, grading, plus the signed-in student's own result and attendance. It needs no
internet or API key. It is not a general AI, so it does not solve homework.

- Add or edit ready answers: *Academic setup > Chatbot answers* (question, keywords, answer, Bangla answer).
- When it has no answer, a student can send the question to the office. Staff reply under *Student questions*.
- Messages about self-harm, abuse or bullying get a fixed safety reply (999 and 1098) and are not stored.
- The notices and ready answers in the demo database are samples. Replace them with the school's real ones.

### Accounts
- **Students** sign up from the sign-in page (*Student sign up*).
  - *New student*: fills in the form and chooses a username and password. The request appears under *Sign-up requests*,
    where an administrator checks it, sets the section and roll, and approves or rejects it. Only then can the student sign in,
    with the chosen username or the new student ID.
  - *I have a student ID*: for a student the office has registered without a portal password. The student ID, birthday and
    guardian mobile must match. The account works at once.
- **Teachers** cannot sign up. An administrator opens *Teachers > Register teacher* and enters the name and a password. The
  username (t015, t016 ...) is shown after saving. A forgotten password is replaced on the teacher's *Edit* page.
- **Administrators**: see below.

### Admin password
Change it on the site: sign in as admin, open *Change password* in the menu. Or in the terminal, also when it is forgotten:

```bash
python manage.py changepassword admin
```

Another administrator: `python manage.py createsuperuser`. Passwords need 8 characters or more, not only numbers.

### Duplicate students
Registration stops when a similar student exists: the same name with the same birthday or guardian phone, or nearly
the same name with both the same. The page lists the match. If it really is another person, tick
*This is a different student* and save again. Twins with different names are accepted without a question.

### Backup and restore
- A backup is one zip file with the database and photos, in the `backups` folder. It contains personal data.
- One is made each day when an administrator first opens the dashboard. The newest 30 daily ones are kept.
- Download copies to another device: a backup on the same computer does not help if that computer breaks.
- Restore asks for your password, backs up the current data first, then signs everyone out.
- From the command line: `python manage.py backup_db`, `python manage.py backup_db --daily` (for Task Scheduler or
  cron), and `python manage.py restore_db backups/<file>.zip`.
- This covers SQLite. With PostgreSQL or MySQL, use that database's own backup tool.

### Grading rules (edit in `sms/utils.py`)
80-100 A+ (5.00) | 70-79 A (4.00) | 60-69 A- (3.50) | 50-59 B (3.00) | 40-49 C (2.00) |
33-39 D (1.00) | below 33 F (0.00). Failing any subject gives GPA 0.00. Pass mark and full mark
are set per subject.

### Permissions
Admin: everything, including students, teachers, exams, notices, assignments, history, backups and the Setup area
(`/admin/`: school profile, academic years, classes, sections, subjects).
Teacher: view students, teachers and results; take attendance only as **class teacher** of a section; enter marks only
for the **subjects and sections assigned** to them; answer student questions.
Student: own portal, own result card, notices and the assistant.

## Project layout
```
config/            settings, root urls
sms/models.py      SchoolProfile, AcademicYear, ClassLevel, Section, Subject, Teacher, Student,
                   TeachingAssignment, Attendance, Exam, Mark, Notice, FAQ, ChatMessage, HelpQuestion, ChangeLog
sms/access.py      who may open which page, and which sections a teacher may edit
sms/history.py     change history   sms/backup.py   backup and restore
sms/chatbot.py     school assistant   sms/tests.py   python manage.py test
sms/views.py       all pages            sms/forms.py   validated forms
sms/utils.py       grading + results    sms/templates  HTML (flat UI)
static/css/app.css design system        static/js/app.js  small helpers
sms/management/commands/seed_demo.py    demo data
```

## Settings (environment variables)

| Name | Default | Meaning |
|------|---------|---------|
| `DJANGO_DEBUG` | off | Set to `1` only while developing |
| `DJANGO_SECRET_KEY` | made on first start | Otherwise kept in `secret_key.txt`. Never share or commit that file |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | Add the server name or IP address, separated by commas |
| `DJANGO_HTTPS` | off | Set to `1` when the site is served over https |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | e.g. `https://school.example.com` |
| `DJANGO_AUTO_BACKUP` | on | Set to `0` to stop the daily automatic backup |
| `DJANGO_BACKUP_DIR` | `backups` | Another folder, for example on a second disk |

## Before real use
1. Get the school's permission to use its name and logo, and confirm classes, subjects and the grading scale.
2. Remove the demo data and create your own administrator with a strong password (`python manage.py createsuperuser`).
3. Set `DJANGO_ALLOWED_HOSTS`, serve the site over https with `DJANGO_HTTPS=1`, and use a production server such as
   Gunicorn or Waitress instead of `runserver`.
4. Restore a backup once on a test copy, so you know it works.
