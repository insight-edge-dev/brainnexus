-- Local dev only. Enables pgvector in the dev database (T05 owns real schema + forced RLS via Alembic).
CREATE EXTENSION IF NOT EXISTS vector;
