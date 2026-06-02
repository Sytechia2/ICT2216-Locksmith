# ICT 2216 Project — Flask MVC Web App

A Python Flask web application built using the **Model-View-Controller (MVC)** architectural pattern. This skeleton provides a clean separation of concerns, making the codebase easier to maintain, test, and extend.

---

## Table of Contents

- [Architecture Overview](#architecture-overview)
- [Project Structure](#project-structure)
- [File / Folder Reference](#file--folder-reference)
- [Prerequisites](#prerequisites)
- [Setup & Installation](#setup--installation)
- [Running the App](#running-the-app)
- [API Endpoints](#api-endpoints)
- [Extending the App](#extending-the-app)
- [Tech Stack](#tech-stack)

---

## Architecture Overview

This project follows the **MVC** pattern:

| Layer          | Responsibility                                              | Location              |
| -------------- | ----------------------------------------------------------- | --------------------- |
| **Model**      | Data structure, database schema, business logic             | `app/models/`         |
| **View**       | Presentation layer — HTML templates, CSS, static assets     | `app/views/`          |
| **Controller** | Handles HTTP requests, coordinates Models and Views         | `app/controllers/`    |

The app uses the **Application Factory** pattern (`create_app()`) so that configuration and extensions can be initialized cleanly, and **Blueprints** to modularize routes.

---

## Project Structure

```
ICT 2216 Project/
│
├── app/                          # Main application package
│   ├── __init__.py               # App factory: creates and configures Flask app
│   ├── extensions.py             # Shared extensions (SQLAlchemy instance)
│   │
│   ├── controllers/              # CONTROLLER layer — request handlers
│   │   ├── __init__.py
│   │   └── main_controller.py    # Main blueprint: routes for "/" and "/users"
│   │
│   ├── models/                   # MODEL layer — database models
│   │   ├── __init__.py
│   │   └── user.py               # Example User model
│   │
│   └── views/                    # VIEW layer — templates & static assets
│       ├── templates/            # Jinja2 HTML templates
│       │   ├── base.html         # Base layout (header, nav, content block)
│       │   └── index.html        # Home page
│       └── static/
│           └── css/
│               └── style.css     # Stylesheet
│
├── config.py                     # Configuration (env vars, DB URI, secret key)
├── run.py                        # Entry point — starts the dev server
├── requirements.txt              # Python dependencies
├── .gitignore                    # Git ignore rules
└── README.md                     # This file
```

---

## File / Folder Reference

### `app/__init__.py`
The **application factory**. Defines `create_app()` which:
- Instantiates the Flask app
- Loads configuration from `config.py`
- Initializes extensions (e.g. SQLAlchemy)
- Registers blueprints (controllers)
- Creates database tables on startup

### `app/extensions.py`
Holds shared extension instances (currently just `db = SQLAlchemy()`). Keeping these in their own module avoids circular imports between models and the app factory.

### `app/controllers/`
Each controller is a Flask **Blueprint** that groups related routes. Add new controllers here (e.g. `auth_controller.py`, `admin_controller.py`) and register them in `app/__init__.py`.

### `app/models/`
SQLAlchemy ORM models. Each model maps to a database table. The example `User` model demonstrates fields, defaults, and a `to_dict()` helper for JSON serialization.

### `app/views/`
- **`templates/`** — Jinja2 templates. `base.html` provides a shared layout that other templates `extend`.
- **`static/`** — CSS, JavaScript, images served directly by Flask.

### `config.py`
Centralized configuration. Reads from environment variables with sensible defaults:
- `SECRET_KEY` — used for session signing (override in production)
- `DATABASE_URL` — defaults to a local SQLite file `app.db`

### `run.py`
The entry point. Calls `create_app()` and runs the development server with debug mode enabled.

---

## Prerequisites

- **Python 3.10+**
- **pip** (comes with Python)
- (Optional) **virtualenv** for isolated dependencies

---

## Setup & Installation

### 1. Clone / open the project

```powershell
cd "C:\Users\warlo\Documents\ICT 2216 Project"
```

### 2. Create and activate a virtual environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```powershell
pip install -r requirements.txt
```

---

## Running the App

```powershell
python run.py
```

The server will start at **http://127.0.0.1:5000**.

A SQLite database file (`app.db`) is created automatically on first run.

---

## API Endpoints

| Method | Endpoint  | Description                                       |
| ------ | --------- | ------------------------------------------------- |
| GET    | `/`       | Renders the home page (`index.html`)              |
| GET    | `/users`  | Returns all users as JSON                         |
| POST   | `/users`  | Creates a user. Body: `{"username": "...", "email": "..."}` |

**Example — create a user:**
```powershell
curl -X POST http://127.0.0.1:5000/users `
     -H "Content-Type: application/json" `
     -d '{\"username\": \"alice\", \"email\": \"alice@example.com\"}'
```

---

## Extending the App

### Adding a new model
1. Create `app/models/<name>.py` defining a class that inherits from `db.Model`.
2. Import it in `app/models/__init__.py` so `db.create_all()` picks it up.

### Adding a new controller
1. Create `app/controllers/<name>_controller.py` and define a `Blueprint`.
2. Register it inside `create_app()` in `app/__init__.py`:
   ```python
   from .controllers.auth_controller import auth_bp
   app.register_blueprint(auth_bp, url_prefix="/auth")
   ```

### Adding a new page
1. Create a new template under `app/views/templates/` extending `base.html`.
2. Add a route in the relevant controller that calls `render_template("your_page.html")`.

---

## Tech Stack

- **[Flask](https://flask.palletsprojects.com/)** — micro web framework
- **[Flask-SQLAlchemy](https://flask-sqlalchemy.palletsprojects.com/)** — ORM integration
- **[Jinja2](https://jinja.palletsprojects.com/)** — templating engine (bundled with Flask)
- **SQLite** — default database (swap via `DATABASE_URL`)

---

## License

For academic use — ICT 2216 coursework.


## Kevin's update
Setup Guide
Prerequisites
Python 3.10+
pip
A Gmail account (for sending emails)
Git
1. Clone the repository

git clone https://github.com/YOUR_USERNAME/ICT2216-Locksmith.git
cd ICT2216-Locksmith
2. Create and activate a virtual environment

python -m venv venv

# Windows
venv\Scripts\activate

# Mac/Linux
source venv/bin/activate
3. Install dependencies

pip install -r requirements.txt
4. Create your .env file
Copy the example file:


cp .env.example .env
Then fill in .env:


SECRET_KEY=your-random-secret-key-here

# Gmail SMTP
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
MAIL_USE_TLS=true
MAIL_USERNAME=your-gmail@gmail.com
MAIL_PASSWORD=your-gmail-app-password
MAIL_DEFAULT_SENDER=your-gmail@gmail.com

# HIBP offline breach list (optional — skipped if not set)
HIBP_LIST_PATH=

# Rate limiter (memory:// for dev, redis://... for production)
RATELIMIT_STORAGE_URI=memory://

# Session cookie (set to true only behind HTTPS/nginx)
SESSION_COOKIE_SECURE=false
Getting a Gmail App Password:

Go to your Google Account → Security → 2-Step Verification (must be enabled)
Search "App passwords" → create one for "Mail"
Paste the 16-character password into MAIL_PASSWORD
5. (Optional) HIBP offline breach list
The app checks passwords against the Have I Been Pwned database. To enable it:

Download the SHA-1 ordered list from https://haveibeenpwned.com/Passwords
Set the path in .env:

HIBP_LIST_PATH=C:/path/to/pwned-passwords-sha1-ordered-by-hash-v8.txt
If left empty, the HIBP check is skipped with a warning in the logs.

6. Run the app

python run.py
Visit http://127.0.0.1:5000

7. First-time use
Go to /auth/register and create an account
Check your email and click the verification link
Log in at /auth/login