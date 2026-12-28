import re
import sqlite3

from adapters.store.sqlite import MIGRATIONS, SqliteStore
from models import Filter


def test_v1_database_upgrades_to_string_ids(tmp_path):
    path = tmp_path / "memory.db"
    conn = sqlite3.connect(path)
    conn.executescript(f"BEGIN; {MIGRATIONS[0]}; PRAGMA user_version = 1; COMMIT;")
    conn.execute("INSERT INTO memories (content, kind, scope, agent) VALUES ('User lives in Pune', 'semantic', 'global', 'x')")
    conn.commit()
    conn.close()

    store = SqliteStore(path)

    [memory] = store.list(Filter(), 10)
    assert memory.content == "User lives in Pune"
    assert re.fullmatch(r"[0-9a-f]{32}", memory.id)
    assert [h.id for h in store.keyword_search("Pune", Filter(), 5)] == [memory.id]

    store.delete(memory.id)
    assert store.keyword_search("Pune", Filter(), 5) == []
