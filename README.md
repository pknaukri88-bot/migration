# DB Migration Manager

A production-ready Streamlit + MySQL application for tracking database migration projects, objects, scripts, validations, and reports.

## Project structure

```text
.
├── app.py
├── requirements.txt
├── .gitignore
└── README.md
```

## MySQL setup

Create the database first:

```sql
CREATE DATABASE db_migration_manager CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

The app creates the required tables automatically on startup.

## Local run

```bash
pip install -r requirements.txt
streamlit run app.py
```

You can use the login form locally, or create `.streamlit/secrets.toml`:

```toml
[mysql]
host = "your-host"
port = 3306
user = "your-user"
password = "your-password"
database = "db_migration_manager"
```

## Deploy on Streamlit Community Cloud

1. Push these files to a GitHub repository.
2. Go to Streamlit Community Cloud.
3. Create a new app from your GitHub repository.
4. Set the main file path to `app.py`.
5. Add this in **App settings > Secrets**:

```toml
[mysql]
host = "your-public-mysql-host"
port = 3306
user = "your-user"
password = "your-password"
database = "db_migration_manager"
```

6. Deploy.

## Important production notes

- Do not commit database passwords to GitHub.
- Your MySQL server must be reachable from Streamlit Cloud.
- Prefer a restricted MySQL user instead of root.
- Allow only required database privileges: `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `CREATE`, `ALTER`, `INDEX`, and `REFERENCES`.
