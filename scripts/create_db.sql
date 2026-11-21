-- For a PostgreSQL installed WITHOUT Docker (Windows installer, Postgres.app, Homebrew, a VM).
-- Run once as the admin user:   psql -U postgres -f scripts/create_db.sql
-- Then change the password below with:  ALTER USER copilot WITH PASSWORD '<your own>';
CREATE USER copilot WITH PASSWORD 'change-me';
CREATE DATABASE copilot OWNER copilot;
CREATE DATABASE copilot_test OWNER copilot;
