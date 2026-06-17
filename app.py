"""
DB Migration Manager
Production-ready Streamlit + MySQL application.

Deploy on Streamlit Community Cloud with GitHub and configure DB credentials
in Streamlit secrets. See README.md for details.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterable

import mysql.connector
import pandas as pd
import streamlit as st
from mysql.connector import Error, pooling

APP_TITLE = "DB Migration Manager"
APP_ICON = "🛢️"

PROJECT_STATUSES = ["Planned", "In Progress", "Completed", "Failed", "On Hold"]
MIGRATION_TYPES = ["Full DB", "Schema Only", "Data Only", "Table Level", "Cloud Migration"]
OBJECT_TYPES = ["Table", "View", "Procedure", "Function", "Index", "Trigger"]
OBJECT_STATUSES = ["Pending", "In Progress", "Completed", "Failed"]
SCRIPT_TYPES = ["DDL", "DML", "Data Load", "Index", "Validation", "Rollback"]
SCRIPT_STATUSES = ["Pending", "Approved", "Executed", "Failed", "Rolled Back"]
VALIDATION_TYPES = ["Row Count", "Checksum", "Sample Data", "Null Check", "Duplicate Check", "Constraint Check"]
VALIDATION_STATUSES = ["Pending", "Passed", "Failed"]

st.set_page_config(page_title=APP_TITLE, page_icon=APP_ICON, layout="wide")


# -----------------------------------------------------------------------------
# Database configuration
# -----------------------------------------------------------------------------
def has_streamlit_secrets() -> bool:
    try:
        return "mysql" in st.secrets
    except Exception:
        return False


def get_db_config_from_secrets() -> dict[str, Any] | None:
    if not has_streamlit_secrets():
        return None

    mysql_secrets = st.secrets["mysql"]
    required = ["host", "port", "user", "password", "database"]
    missing = [key for key in required if key not in mysql_secrets]
    if missing:
        st.error(f"Missing Streamlit secrets: mysql.{', mysql.'.join(missing)}")
        return None

    return {
        "host": mysql_secrets["host"],
        "port": int(mysql_secrets["port"]),
        "user": mysql_secrets["user"],
        "password": mysql_secrets["password"],
        "database": mysql_secrets["database"],
        "autocommit": False,
        "connection_timeout": 10,
    }


def get_active_db_config() -> dict[str, Any] | None:
    secrets_config = get_db_config_from_secrets()
    if secrets_config:
        return secrets_config
    return st.session_state.get("db_config")


@st.cache_resource(show_spinner=False)
def get_connection_pool(config_key: tuple) -> pooling.MySQLConnectionPool:
    config = dict(config_key)
    return pooling.MySQLConnectionPool(
        pool_name="migration_manager_pool",
        pool_size=5,
        pool_reset_session=True,
        **config,
    )


def make_config_key(config: dict[str, Any]) -> tuple:
    return tuple(sorted(config.items()))


@contextmanager
def db_cursor(dictionary: bool = True):
    config = get_active_db_config()
    if not config:
        raise RuntimeError("Database is not configured.")

    pool = get_connection_pool(make_config_key(config))
    conn = pool.get_connection()
    cursor = conn.cursor(dictionary=dictionary)
    try:
        yield conn, cursor
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def execute_sql(query: str, params: Iterable[Any] | None = None) -> None:
    with db_cursor() as (_, cursor):
        cursor.execute(query, tuple(params or ()))


def fetch_all(query: str, params: Iterable[Any] | None = None) -> list[dict[str, Any]]:
    with db_cursor() as (_, cursor):
        cursor.execute(query, tuple(params or ()))
        return cursor.fetchall()


def fetch_one(query: str, params: Iterable[Any] | None = None) -> dict[str, Any] | None:
    rows = fetch_all(query, params)
    return rows[0] if rows else None


def test_connection(config: dict[str, Any]) -> None:
    conn = mysql.connector.connect(**config)
    conn.close()


# -----------------------------------------------------------------------------
# Schema
# -----------------------------------------------------------------------------
def init_tables() -> None:
    ddl_statements = [
        """
        CREATE TABLE IF NOT EXISTS migration_projects (
            project_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            project_name VARCHAR(150) NOT NULL,
            source_db VARCHAR(150) NOT NULL,
            target_db VARCHAR(150) NOT NULL,
            migration_type ENUM('Full DB','Schema Only','Data Only','Table Level','Cloud Migration') NOT NULL,
            status ENUM('Planned','In Progress','Completed','Failed','On Hold') NOT NULL DEFAULT 'Planned',
            planned_start DATETIME NULL,
            planned_end DATETIME NULL,
            actual_start DATETIME NULL,
            actual_end DATETIME NULL,
            created_by VARCHAR(100) NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT chk_project_dates CHECK (
                planned_end IS NULL OR planned_start IS NULL OR planned_end >= planned_start
            ),
            INDEX idx_projects_status (status),
            INDEX idx_projects_created_at (created_at),
            INDEX idx_projects_name (project_name)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS migration_objects (
            object_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            project_id BIGINT UNSIGNED NOT NULL,
            object_type ENUM('Table','View','Procedure','Function','Index','Trigger') NOT NULL,
            source_object_name VARCHAR(200) NOT NULL,
            target_object_name VARCHAR(200) NOT NULL,
            migration_status ENUM('Pending','In Progress','Completed','Failed') NOT NULL DEFAULT 'Pending',
            row_count_source BIGINT UNSIGNED NOT NULL DEFAULT 0,
            row_count_target BIGINT UNSIGNED NOT NULL DEFAULT 0,
            error_message TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_objects_project FOREIGN KEY (project_id)
                REFERENCES migration_projects(project_id) ON DELETE CASCADE,
            CONSTRAINT uq_project_source_object UNIQUE (project_id, object_type, source_object_name),
            INDEX idx_objects_project_status (project_id, migration_status),
            INDEX idx_objects_source_target (source_object_name, target_object_name)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS migration_scripts (
            script_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            project_id BIGINT UNSIGNED NOT NULL,
            script_name VARCHAR(200) NOT NULL,
            script_type ENUM('DDL','DML','Data Load','Index','Validation','Rollback') NOT NULL,
            execution_order INT UNSIGNED NOT NULL DEFAULT 1,
            script_status ENUM('Pending','Approved','Executed','Failed','Rolled Back') NOT NULL DEFAULT 'Pending',
            sql_script LONGTEXT NULL,
            rollback_script LONGTEXT NULL,
            executed_at DATETIME NULL,
            executed_by VARCHAR(100) NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_scripts_project FOREIGN KEY (project_id)
                REFERENCES migration_projects(project_id) ON DELETE CASCADE,
            CONSTRAINT uq_project_script_order UNIQUE (project_id, execution_order, script_name),
            INDEX idx_scripts_project_order (project_id, execution_order),
            INDEX idx_scripts_status (script_status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS migration_validation_results (
            validation_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            project_id BIGINT UNSIGNED NOT NULL,
            object_id BIGINT UNSIGNED NULL,
            validation_type ENUM('Row Count','Checksum','Sample Data','Null Check','Duplicate Check','Constraint Check') NOT NULL,
            source_value VARCHAR(500) NULL,
            target_value VARCHAR(500) NULL,
            validation_status ENUM('Pending','Passed','Failed') NOT NULL DEFAULT 'Pending',
            mismatch_details TEXT NULL,
            validated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_validation_project FOREIGN KEY (project_id)
                REFERENCES migration_projects(project_id) ON DELETE CASCADE,
            CONSTRAINT fk_validation_object FOREIGN KEY (object_id)
                REFERENCES migration_objects(object_id) ON DELETE SET NULL,
            INDEX idx_validation_project_status (project_id, validation_status),
            INDEX idx_validation_object (object_id),
            INDEX idx_validation_type (validation_type)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ]

    for ddl in ddl_statements:
        execute_sql(ddl)


# -----------------------------------------------------------------------------
# UI helpers
# -----------------------------------------------------------------------------
def clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def show_table(query: str, params: Iterable[Any] | None = None) -> pd.DataFrame:
    rows = fetch_all(query, params)
    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True)
    return df


def get_projects() -> list[dict[str, Any]]:
    return fetch_all(
        "SELECT project_id, project_name FROM migration_projects ORDER BY project_id DESC"
    )


def project_selectbox(label: str = "Select Project") -> int | None:
    projects = get_projects()
    if not projects:
        st.warning("No migration projects found. Create a project first.")
        return None

    options = {f"{row['project_id']} - {row['project_name']}": row["project_id"] for row in projects}
    selected = st.selectbox(label, list(options.keys()))
    return int(options[selected])


def handle_db_error(error: Exception) -> None:
    st.error(f"Database operation failed: {error}")


# -----------------------------------------------------------------------------
# Login / setup
# -----------------------------------------------------------------------------
def login_screen() -> None:
    st.title(f"{APP_ICON} {APP_TITLE}")
    st.info("For production deployment, use Streamlit secrets. This login form is only for local testing.")

    with st.form("mysql_login_form"):
        col1, col2 = st.columns(2)
        with col1:
            host = st.text_input("Host", value="localhost")
            user = st.text_input("Username", value="root")
            database = st.text_input("Database Name", value="db_migration_manager")
        with col2:
            port = st.number_input("Port", value=3306, min_value=1, max_value=65535)
            password = st.text_input("Password", type="password")

        submitted = st.form_submit_button("Connect")

    if submitted:
        config = {
            "host": clean_text(host),
            "port": int(port),
            "user": clean_text(user),
            "password": password,
            "database": clean_text(database),
            "autocommit": False,
            "connection_timeout": 10,
        }
        try:
            test_connection(config)
            st.session_state.db_config = config
            st.session_state.db_connected = True
            init_tables()
            st.success("Connected successfully.")
            st.rerun()
        except Error as error:
            st.error(f"MySQL connection failed: {error}")
            st.info("Create the database first, for example: CREATE DATABASE db_migration_manager;")


def ensure_database_ready() -> bool:
    if get_db_config_from_secrets():
        st.session_state.db_connected = True
        try:
            init_tables()
            return True
        except Exception as error:
            st.error(f"Database initialization failed: {error}")
            return False

    if not st.session_state.get("db_connected"):
        login_screen()
        return False

    try:
        init_tables()
        return True
    except Exception as error:
        st.error(f"Database initialization failed: {error}")
        return False


# -----------------------------------------------------------------------------
# Pages
# -----------------------------------------------------------------------------
def dashboard_page() -> None:
    st.title("📊 Migration Dashboard")

    totals = {
        "Projects": fetch_one("SELECT COUNT(*) AS total FROM migration_projects")["total"],
        "Objects": fetch_one("SELECT COUNT(*) AS total FROM migration_objects")["total"],
        "Scripts": fetch_one("SELECT COUNT(*) AS total FROM migration_scripts")["total"],
        "Validations": fetch_one("SELECT COUNT(*) AS total FROM migration_validation_results")["total"],
    }

    cols = st.columns(4)
    for col, (label, value) in zip(cols, totals.items()):
        col.metric(label, value)

    st.subheader("Project Status Summary")
    show_table(
        """
        SELECT status, COUNT(*) AS total
        FROM migration_projects
        GROUP BY status
        ORDER BY total DESC
        """
    )

    st.subheader("Recent Projects")
    show_table(
        """
        SELECT project_id, project_name, source_db, target_db, migration_type, status, created_at
        FROM migration_projects
        ORDER BY project_id DESC
        LIMIT 10
        """
    )


def projects_page() -> None:
    st.title("📁 Migration Projects")

    with st.expander("Create New Project", expanded=True):
        with st.form("create_project_form", clear_on_submit=True):
            col1, col2 = st.columns(2)
            with col1:
                project_name = st.text_input("Project Name")
                source_db = st.text_input("Source DB", placeholder="legacy_mysql_db")
                target_db = st.text_input("Target DB", placeholder="new_mysql_db")
                created_by = st.text_input("Created By")
            with col2:
                migration_type = st.selectbox("Migration Type", MIGRATION_TYPES)
                status = st.selectbox("Status", PROJECT_STATUSES)
                planned_start = st.date_input("Planned Start", value=date.today())
                planned_end = st.date_input("Planned End", value=date.today())

            submitted = st.form_submit_button("Save Project")

        if submitted:
            if not clean_text(project_name) or not clean_text(source_db) or not clean_text(target_db):
                st.error("Project Name, Source DB, and Target DB are required.")
            elif planned_end < planned_start:
                st.error("Planned End cannot be earlier than Planned Start.")
            else:
                try:
                    execute_sql(
                        """
                        INSERT INTO migration_projects
                        (project_name, source_db, target_db, migration_type, status, planned_start, planned_end, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            clean_text(project_name),
                            clean_text(source_db),
                            clean_text(target_db),
                            migration_type,
                            status,
                            datetime.combine(planned_start, datetime.min.time()),
                            datetime.combine(planned_end, datetime.min.time()),
                            clean_text(created_by),
                        ),
                    )
                    st.success("Project created successfully.")
                    st.rerun()
                except Exception as error:
                    handle_db_error(error)

    st.subheader("All Projects")
    show_table(
        """
        SELECT project_id, project_name, source_db, target_db, migration_type, status,
               planned_start, planned_end, actual_start, actual_end, created_by, created_at, updated_at
        FROM migration_projects
        ORDER BY project_id DESC
        """
    )

    st.subheader("Update Project Status")
    project_id = project_selectbox("Project")
    if project_id:
        new_status = st.selectbox("New Status", PROJECT_STATUSES, key="project_status_update")
        if st.button("Update Status"):
            try:
                if new_status == "In Progress":
                    execute_sql(
                        """
                        UPDATE migration_projects
                        SET status = %s, actual_start = COALESCE(actual_start, %s)
                        WHERE project_id = %s
                        """,
                        (new_status, datetime.now(), project_id),
                    )
                elif new_status in ["Completed", "Failed"]:
                    execute_sql(
                        """
                        UPDATE migration_projects
                        SET status = %s, actual_end = %s
                        WHERE project_id = %s
                        """,
                        (new_status, datetime.now(), project_id),
                    )
                else:
                    execute_sql("UPDATE migration_projects SET status = %s WHERE project_id = %s", (new_status, project_id))
                st.success("Project status updated.")
                st.rerun()
            except Exception as error:
                handle_db_error(error)


def objects_page() -> None:
    st.title("🧱 Migration Objects")
    project_id = project_selectbox("Select Project for Object")
    if not project_id:
        return

    with st.expander("Add Migration Object", expanded=True):
        with st.form("add_object_form", clear_on_submit=True):
            col1, col2 = st.columns(2)
            with col1:
                object_type = st.selectbox("Object Type", OBJECT_TYPES)
                source_object_name = st.text_input("Source Object Name")
                target_object_name = st.text_input("Target Object Name")
                migration_status = st.selectbox("Migration Status", OBJECT_STATUSES)
            with col2:
                row_count_source = st.number_input("Source Row Count", min_value=0, value=0)
                row_count_target = st.number_input("Target Row Count", min_value=0, value=0)
                error_message = st.text_area("Error Message")

            submitted = st.form_submit_button("Save Object")

        if submitted:
            if not clean_text(source_object_name) or not clean_text(target_object_name):
                st.error("Source Object Name and Target Object Name are required.")
            else:
                try:
                    execute_sql(
                        """
                        INSERT INTO migration_objects
                        (project_id, object_type, source_object_name, target_object_name,
                         migration_status, row_count_source, row_count_target, error_message)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            project_id,
                            object_type,
                            clean_text(source_object_name),
                            clean_text(target_object_name),
                            migration_status,
                            int(row_count_source),
                            int(row_count_target),
                            clean_text(error_message),
                        ),
                    )
                    st.success("Migration object added.")
                    st.rerun()
                except Exception as error:
                    handle_db_error(error)

    st.subheader("Objects")
    show_table(
        """
        SELECT object_id, object_type, source_object_name, target_object_name,
               migration_status, row_count_source, row_count_target,
               CAST(row_count_source AS SIGNED) - CAST(row_count_target AS SIGNED) AS row_count_difference,
               error_message, created_at, updated_at
        FROM migration_objects
        WHERE project_id = %s
        ORDER BY object_id DESC
        """,
        (project_id,),
    )


def scripts_page() -> None:
    st.title("📜 Migration Scripts")
    project_id = project_selectbox("Select Project for Script")
    if not project_id:
        return

    with st.expander("Add Migration Script", expanded=True):
        with st.form("add_script_form", clear_on_submit=True):
            script_name = st.text_input("Script Name")
            script_type = st.selectbox("Script Type", SCRIPT_TYPES)
            execution_order = st.number_input("Execution Order", min_value=1, value=1)
            script_status = st.selectbox("Script Status", SCRIPT_STATUSES)
            sql_script = st.text_area("SQL Script", height=160)
            rollback_script = st.text_area("Rollback Script", height=120)
            executed_by = st.text_input("Executed By")
            submitted = st.form_submit_button("Save Script")

        if submitted:
            if not clean_text(script_name):
                st.error("Script Name is required.")
            else:
                try:
                    execute_sql(
                        """
                        INSERT INTO migration_scripts
                        (project_id, script_name, script_type, execution_order, script_status,
                         sql_script, rollback_script, executed_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            project_id,
                            clean_text(script_name),
                            script_type,
                            int(execution_order),
                            script_status,
                            clean_text(sql_script),
                            clean_text(rollback_script),
                            clean_text(executed_by),
                        ),
                    )
                    st.success("Script saved.")
                    st.rerun()
                except Exception as error:
                    handle_db_error(error)

    st.subheader("Scripts")
    show_table(
        """
        SELECT script_id, script_name, script_type, execution_order, script_status,
               executed_at, executed_by, created_at, updated_at
        FROM migration_scripts
        WHERE project_id = %s
        ORDER BY execution_order ASC, script_id ASC
        """,
        (project_id,),
    )

    st.subheader("Mark Script as Executed")
    scripts = fetch_all(
        """
        SELECT script_id, script_name
        FROM migration_scripts
        WHERE project_id = %s
        ORDER BY execution_order ASC, script_id ASC
        """,
        (project_id,),
    )
    if scripts:
        options = {f"{row['script_id']} - {row['script_name']}": row["script_id"] for row in scripts}
        selected_script = st.selectbox("Script", list(options.keys()))
        executed_by = st.text_input("Executed By", key="mark_executed_by")
        if st.button("Mark Executed"):
            try:
                execute_sql(
                    """
                    UPDATE migration_scripts
                    SET script_status = 'Executed', executed_at = %s, executed_by = COALESCE(%s, executed_by)
                    WHERE script_id = %s AND project_id = %s
                    """,
                    (datetime.now(), clean_text(executed_by), options[selected_script], project_id),
                )
                st.success("Script marked as executed.")
                st.rerun()
            except Exception as error:
                handle_db_error(error)


def validation_page() -> None:
    st.title("✅ Migration Validation")
    project_id = project_selectbox("Select Project for Validation")
    if not project_id:
        return

    objects = fetch_all(
        """
        SELECT object_id, source_object_name, target_object_name
        FROM migration_objects
        WHERE project_id = %s
        ORDER BY object_id DESC
        """,
        (project_id,),
    )

    with st.expander("Add Validation Result", expanded=True):
        with st.form("add_validation_form", clear_on_submit=True):
            object_options = {"Project Level Validation": None}
            object_options.update(
                {
                    f"{row['object_id']} - {row['source_object_name']} -> {row['target_object_name']}": row["object_id"]
                    for row in objects
                }
            )
            selected_object = st.selectbox("Object", list(object_options.keys()))
            object_id = object_options[selected_object]
            validation_type = st.selectbox("Validation Type", VALIDATION_TYPES)

            col1, col2 = st.columns(2)
            with col1:
                source_value = st.text_input("Source Value")
            with col2:
                target_value = st.text_input("Target Value")

            validation_status = st.selectbox("Validation Status", VALIDATION_STATUSES)
            mismatch_details = st.text_area("Mismatch Details")
            submitted = st.form_submit_button("Save Validation")

        if submitted:
            try:
                execute_sql(
                    """
                    INSERT INTO migration_validation_results
                    (project_id, object_id, validation_type, source_value, target_value,
                     validation_status, mismatch_details)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        project_id,
                        object_id,
                        validation_type,
                        clean_text(source_value),
                        clean_text(target_value),
                        validation_status,
                        clean_text(mismatch_details),
                    ),
                )
                st.success("Validation result saved.")
                st.rerun()
            except Exception as error:
                handle_db_error(error)

    st.subheader("Validation Results")
    show_table(
        """
        SELECT v.validation_id, v.validation_type, o.source_object_name, o.target_object_name,
               v.source_value, v.target_value, v.validation_status,
               v.mismatch_details, v.validated_at
        FROM migration_validation_results v
        LEFT JOIN migration_objects o ON v.object_id = o.object_id
        WHERE v.project_id = %s
        ORDER BY v.validation_id DESC
        """,
        (project_id,),
    )


def reports_page() -> None:
    st.title("📑 Reports")

    st.subheader("Project Migration Report")
    show_table(
        """
        SELECT
            p.project_id,
            p.project_name,
            p.source_db,
            p.target_db,
            p.migration_type,
            p.status,
            COUNT(DISTINCT o.object_id) AS total_objects,
            COUNT(DISTINCT s.script_id) AS total_scripts,
            COUNT(DISTINCT v.validation_id) AS total_validations
        FROM migration_projects p
        LEFT JOIN migration_objects o ON p.project_id = o.project_id
        LEFT JOIN migration_scripts s ON p.project_id = s.project_id
        LEFT JOIN migration_validation_results v ON p.project_id = v.project_id
        GROUP BY p.project_id, p.project_name, p.source_db, p.target_db, p.migration_type, p.status
        ORDER BY p.project_id DESC
        """
    )

    st.subheader("Failed Objects")
    show_table(
        """
        SELECT p.project_name, o.object_id, o.object_type,
               o.source_object_name, o.target_object_name,
               o.error_message, o.created_at
        FROM migration_objects o
        JOIN migration_projects p ON o.project_id = p.project_id
        WHERE o.migration_status = 'Failed'
        ORDER BY o.object_id DESC
        """
    )

    st.subheader("Failed Validations")
    show_table(
        """
        SELECT p.project_name, v.validation_type, o.source_object_name,
               v.source_value, v.target_value, v.mismatch_details, v.validated_at
        FROM migration_validation_results v
        JOIN migration_projects p ON v.project_id = p.project_id
        LEFT JOIN migration_objects o ON v.object_id = o.object_id
        WHERE v.validation_status = 'Failed'
        ORDER BY v.validation_id DESC
        """
    )

    st.subheader("Export Data")
    report_rows = fetch_all(
        """
        SELECT p.project_id, p.project_name, p.source_db, p.target_db, p.migration_type, p.status,
               p.planned_start, p.planned_end, p.actual_start, p.actual_end,
               p.created_by, p.created_at, p.updated_at
        FROM migration_projects p
        ORDER BY p.project_id DESC
        """
    )
    csv = pd.DataFrame(report_rows).to_csv(index=False).encode("utf-8")
    st.download_button("Download Projects CSV", csv, "migration_projects.csv", "text/csv")


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------
def main() -> None:
    if not ensure_database_ready():
        return

    db_name = get_active_db_config().get("database") if get_active_db_config() else "unknown"
    st.sidebar.title(APP_TITLE)
    st.sidebar.success(f"Connected: {db_name}")

    menu = st.sidebar.radio(
        "Menu",
        ["Dashboard", "Migration Projects", "Migration Objects", "Migration Scripts", "Validation", "Reports"],
    )

    if not has_streamlit_secrets() and st.sidebar.button("Logout"):
        st.session_state.clear()
        st.rerun()

    try:
        if menu == "Dashboard":
            dashboard_page()
        elif menu == "Migration Projects":
            projects_page()
        elif menu == "Migration Objects":
            objects_page()
        elif menu == "Migration Scripts":
            scripts_page()
        elif menu == "Validation":
            validation_page()
        elif menu == "Reports":
            reports_page()
    except Error as error:
        handle_db_error(error)


if __name__ == "__main__":
    main()
