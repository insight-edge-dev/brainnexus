

# REHEARSAL ONLY (tools/ci/release_walk.sh): added at the end of core/amendments.py in the images of a throwaway machine of GitHub. It reads a table that
# only that machine's database has. It accepts nothing for a real server: the images are never published, and the releases of that machine carry the
# name REHEARSAL.
def accepted(conn, part):  # type: ignore[no-redef]  # noqa: F811
    from sqlalchemy import text as sql

    if conn.execute(sql("SELECT to_regclass('rehearsal_acceptance')")).scalar() is None:
        return None
    return True if conn.execute(sql("SELECT 1 FROM rehearsal_acceptance WHERE part = :p"), {"p": part}).first() else None
