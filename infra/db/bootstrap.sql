-- Run ONCE as a superuser / DBA (Terraform does this for RDS via the master user).
-- Separation of duties: migrations run as `kelvin` (owner); the app runs as `kelvin_app` (RLS-bound, non-owner).
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kelvin') THEN
    CREATE ROLE kelvin LOGIN PASSWORD 'kelvin';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kelvin_app') THEN
    CREATE ROLE kelvin_app LOGIN PASSWORD 'kelvin_app' NOBYPASSRLS;
  END IF;
END $$;
SELECT 'CREATE DATABASE kelvin OWNER kelvin' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'kelvin')\gexec
SELECT 'CREATE DATABASE kelvin_test OWNER kelvin' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'kelvin_test')\gexec
