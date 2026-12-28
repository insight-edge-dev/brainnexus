

# REHEARSAL ONLY (tools/ci/release_walk.sh): added at the end of core/release_reviews.py in the images of a throwaway machine of GitHub. The opinions come
# from a table that only that machine's database has; no model is asked.
def reviews(conn, commit, package_sha256):  # type: ignore[no-redef]  # noqa: F811
    from datetime import timedelta

    from sqlalchemy import text as sql

    if conn.execute(sql("SELECT to_regclass('rehearsal_reviews')")).scalar() is None:
        return []
    return [Review(role=role, agent=f"REHEARSAL {role}", verdict=verdict, commit=commit, package_sha256=package_sha256, evidence=("rehearsal",),  # noqa: F821
                   findings="a rehearsal, nobody looked", uncertainty="everything", at=at, expires_at=at + timedelta(days=1))
            for role, verdict, at in conn.execute(sql("SELECT role, verdict, at FROM rehearsal_reviews WHERE commit_sha = :c"), {"c": commit})]
