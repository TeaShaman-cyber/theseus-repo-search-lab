"""Private copies: same-byte rename and WAL counterexample to byte-only trust."""
import json
import shutil
import sqlite3
import tempfile
from pathlib import Path
from profile import digest, locate

from theseus_repo_search.projection import projection_fingerprint


def main():
    source, receipt, _ = locate("bignum-memory")
    before = digest(source)
    with tempfile.TemporaryDirectory(prefix="rs425-byte-control-") as td:
        stage = Path(td) / "stage"
        stage.mkdir()
        original = stage / "index.sqlite"
        shutil.copyfile(source, original)
        expected = projection_fingerprint(original)
        assert expected == receipt["full_projection_fingerprint"]
        physical = digest(original)
        identity = original.stat()
        final = Path(td) / "final"
        stage.rename(final)
        db = final / "index.sqlite"
        assert digest(db) == physical
        assert (db.stat().st_dev, db.stat().st_ino) == (identity.st_dev, identity.st_ino)
        assert projection_fingerprint(db) == expected
        with sqlite3.connect(db) as writer:
            writer.execute("UPDATE nodes SET name=name||'_changed' WHERE id=(SELECT min(id) FROM nodes)")
        assert digest(db) != physical
        assert projection_fingerprint(db) != expected
        wal_db = Path(td) / "wal.sqlite"
        shutil.copyfile(source, wal_db)
        writer = sqlite3.connect(wal_db)
        try:
            assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
            writer.execute("PRAGMA wal_autocheckpoint=0")
            assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            initial = digest(wal_db)
            assert projection_fingerprint(wal_db) == expected
            writer.execute("UPDATE nodes SET name=name||'_changed' WHERE id=(SELECT min(id) FROM nodes)")
            writer.commit()
            assert digest(wal_db) == initial
            assert Path(str(wal_db) + "-wal").stat().st_size > 0
            assert projection_fingerprint(wal_db) != expected
        finally:
            writer.close()
    assert digest(source) == before
    print(json.dumps({"same_inode_rename_preserves_bytes_and_logical": True,
                      "committed_main_file_mutation_detected": True,
                      "wal_mutation_invisible_to_main_file_sha_detected_by_logical": True,
                      "source_unchanged": True, "scratch_removed": True}, indent=2))


if __name__ == "__main__":
    main()
