-- Läuft einmalig beim ersten Start des postgres-Containers (leeres Datenverzeichnis) gegen
-- POSTGRES_DB. pg_trgm für Ähnlichkeits- und Volltextsuche (GOAL.md Abschnitt 10),
-- vector (pgvector) für spätere semantische Suche, unaccent für Umlaut-tolerante Suche.
-- deploy/remote.sh prüft nach jedem Ausrollen, dass pg_trgm und vector vorhanden sind.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS unaccent;
