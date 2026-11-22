"""Run by the compose `migrate` step: apply migrations, then the least-privilege grants, both as the owner role."""
from pathlib import Path

from scientific_dss_kag.store import DatabaseSettings, PostgresStore

store = PostgresStore(DatabaseSettings.from_env())
print("migrations applied:", store.migrate())
with store.connect() as conn:
    conn.execute(Path(__file__).with_name("grants.sql").read_text())
print("grants applied")
