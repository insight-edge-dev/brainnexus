"""Mission 46 (sandbox, pre-T00): a finished file that is stored after its production run is told to the content index. Additive.

A film that failed in its run and was made later from the script of that run is shown on the piece (``content_items``). The index counts
and filters by what a piece is made of, so a stored file that names a production run as its source marks that run as changed. The
existing files are marked once.

Downgrade: the trigger and its function are removed; the marks are read like any other.

Revision ID: 0123_media_made_later
Revises: 0121_shared_copy_end
"""

from alembic import op

revision = "0123_media_made_later"
down_revision = "0121_shared_copy_end"
branch_labels = None
depends_on = None

FORCED = ("media_assets", "content_index_dirty")
RUNS = ("SELECT DISTINCT {a}.tenant_id, 'run', substring(x.ref FROM 'production-run:([0-9a-f-]{{36}})') FROM {src}"
        " jsonb_array_elements_text(CASE WHEN jsonb_typeof({a}.provenance->'derived_from') = 'array'"
        " THEN {a}.provenance->'derived_from' ELSE '[]'::jsonb END) x(ref) WHERE x.ref ~ 'production-run:[0-9a-f-]{{36}}'")


def upgrade() -> None:
    op.execute("CREATE FUNCTION media_assets_content_index() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN"
               " INSERT INTO content_index_dirty (tenant_id, kind, ref) " + RUNS.format(a="NEW", src="") + ";"
               " RETURN NULL; END $$")
    op.execute("CREATE TRIGGER media_assets_content_index AFTER INSERT ON media_assets FOR EACH ROW WHEN (NEW.asset_role IS NOT NULL)"
               " EXECUTE FUNCTION media_assets_content_index()")
    for t in FORCED:  # the owner role reads no client under forced row security
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("INSERT INTO content_index_dirty (tenant_id, kind, ref) " + RUNS.format(a="a", src="media_assets a CROSS JOIN LATERAL"))
    for t in FORCED:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("DROP TRIGGER media_assets_content_index ON media_assets")
    op.execute("DROP FUNCTION media_assets_content_index()")
