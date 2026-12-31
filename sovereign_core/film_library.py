"""Local-first, non-duplicating film asset catalogue for SovereignOS.

Indexes files in place. It does not copy, move, upload, encrypt or delete media.
Hashing is streamed in bounded chunks and SQLite stores metadata only.
"""
from __future__ import annotations
import hashlib, mimetypes, os, sqlite3, stat
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

CHUNK_SIZE = 1024 * 1024
IGNORED_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".cache", "renders_temp", "tmp", "temp"}
MEDIA_EXTENSIONS = {".blend",".fbx",".obj",".glb",".gltf",".usd",".usda",".png",".jpg",".jpeg",".webp",".tif",".tiff",".exr",".wav",".mp3",".flac",".ogg",".mp4",".mov",".mkv",".avi",".srt",".vtt",".ass",".py",".json",".yaml",".yml",".md",".txt",".otf",".ttf",".ttc",".psd",".ai",".svg",".kra",".ora",".aep",".prproj"}

class FilmLibraryError(ValueError):
    """Invalid library root or asset operation."""

class FilmLibrary:
    """SQLite metadata index for one SovereignOS workspace."""
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self):
        """Yield a transaction-scoped connection and always release its OS handle.

        sqlite3.Connection's context manager commits/rolls back but does not close
        the connection. Explicit closure is essential on Windows, where open
        handles prevent workspace upgrades and temporary-directory cleanup.
        """
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA busy_timeout=15000")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _init_db(self):
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS film_roots (
                    id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, label TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS film_assets (
                    id TEXT PRIMARY KEY, root_id TEXT NOT NULL REFERENCES film_roots(id) ON DELETE CASCADE,
                    relative_path TEXT NOT NULL, filename TEXT NOT NULL, extension TEXT NOT NULL,
                    media_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
                    sha256 TEXT, state TEXT NOT NULL DEFAULT 'indexed',
                    indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(root_id, relative_path)
                );
                CREATE INDEX IF NOT EXISTS idx_film_assets_root ON film_assets(root_id,state,filename);
                CREATE INDEX IF NOT EXISTS idx_film_assets_hash ON film_assets(sha256) WHERE sha256 IS NOT NULL;
            """)

    @staticmethod
    def _is_reparse_point(path):
        """Fail closed for symlinks and Windows reparse points (including junctions)."""
        try:
            metadata = Path(path).lstat()
        except OSError:
            return True
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        return stat.S_ISLNK(metadata.st_mode) or bool(
            getattr(metadata, "st_file_attributes", 0) & reparse_flag
        )

    @staticmethod
    def _valid_root(path):
        candidate = Path(path).expanduser().absolute()
        # Check every existing component before resolving. Checking only the
        # final path misses a junction/symlink in an ancestor directory.
        current = Path(candidate.anchor)
        if FilmLibrary._is_reparse_point(current):
            raise FilmLibraryError("Library root has an unsafe filesystem anchor.")
        for part in candidate.parts[1:]:
            current = current / part
            if FilmLibrary._is_reparse_point(current):
                raise FilmLibraryError(
                    "Library root cannot contain symbolic links or Windows reparse points."
                )
        resolved = candidate.resolve(strict=True)
        if not resolved.is_dir():
            raise FilmLibraryError("Library root must be an existing folder.")
        return resolved

    def add_root(self, path, label=None):
        root = self._valid_root(path)
        with self._connect() as db:
            row = db.execute("SELECT id,label FROM film_roots WHERE path=?", (str(root),)).fetchone()
            if row:
                return {"id":row["id"],"path":str(root),"label":row["label"],"existing":True}
            root_id = str(uuid4())
            name = (label or root.name or "Film project").strip()[:100]
            db.execute("INSERT INTO film_roots(id,path,label) VALUES(?,?,?)",(root_id,str(root),name))
        return {"id":root_id,"path":str(root),"label":name,"existing":False}

    @staticmethod
    def _digest(path):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def scan(self, root_id, hash_files=True):
        """Index one explicitly registered root; never follows symlinks.

        Keep a single SQLite connection for the traversal. The previous
        per-file connection/commit pattern made large libraries pay connection,
        journal and transaction setup costs for every asset, causing desktop
        scans to exceed the UI request deadline even when hashing was disabled.
        """
        with self._connect() as db:
            root_row = db.execute("SELECT path FROM film_roots WHERE id=?", (root_id,)).fetchone()
        if not root_row:
            raise FilmLibraryError("Registered film project was not found.")
        root = self._valid_root(root_row["path"])
        seen, indexed, skipped, errors = set(), 0, 0, 0
        def record_walk_error(_error):
            nonlocal errors
            errors += 1

        with self._connect() as db:
            # Read the existing catalogue once. A SELECT for every media file
            # made metadata-only scans unnecessarily expensive on large trees.
            existing = {
                row["relative_path"]: row
                for row in db.execute(
                    "SELECT id,size_bytes,mtime_ns,state,sha256,relative_path FROM film_assets WHERE root_id=?",
                    (root_id,),
                ).fetchall()
            }
            for current, dirs, names in os.walk(
                root, followlinks=False, onerror=record_walk_error
            ):
                current_path = Path(current)
                dirs[:] = [
                    n for n in dirs
                    if n not in IGNORED_DIRS
                    and not FilmLibrary._is_reparse_point(current_path / n)
                    and not n.startswith(".")
                ]
                for name in names:
                    path = current_path / name
                    if FilmLibrary._is_reparse_point(path) or path.suffix.lower() not in MEDIA_EXTENSIONS:
                        skipped += 1
                        continue
                    try:
                        resolved = path.resolve(strict=True)
                        resolved.relative_to(root)
                        st = resolved.stat()
                        relative = resolved.relative_to(root).as_posix()
                        seen.add(relative)
                        old = existing.get(relative)
                        if (
                            old
                            and old["state"] == "indexed"
                            and old["size_bytes"] == st.st_size
                            and old["mtime_ns"] == st.st_mtime_ns
                            and (not hash_files or old["sha256"])
                        ):
                            continue
                        digest = self._digest(resolved) if hash_files else None
                        asset_id = old["id"] if old else str(uuid4())
                        media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
                        db.execute(
                            """
                            INSERT INTO film_assets(
                                id,root_id,relative_path,filename,extension,media_type,
                                size_bytes,mtime_ns,sha256,state,indexed_at
                            )
                            VALUES(?,?,?,?,?,?,?,?,?,'indexed',CURRENT_TIMESTAMP)
                            ON CONFLICT(root_id,relative_path) DO UPDATE SET
                                filename=excluded.filename,extension=excluded.extension,
                                media_type=excluded.media_type,size_bytes=excluded.size_bytes,
                                mtime_ns=excluded.mtime_ns,sha256=excluded.sha256,
                                state='indexed',indexed_at=CURRENT_TIMESTAMP
                            """,
                            (
                                asset_id, root_id, relative, name, path.suffix.lower(),
                                media_type, st.st_size, st.st_mtime_ns, digest,
                            ),
                        )
                        indexed += 1
                    except (OSError, ValueError):
                        errors += 1
            # A partial traversal must never mark unvisited assets as missing.
            # Permission errors, transient I/O failures or files disappearing
            # during the scan make the observed tree incomplete.
            missing = []
            if errors == 0:
                rows = db.execute(
                    "SELECT id,relative_path FROM film_assets WHERE root_id=? AND state='indexed'",
                    (root_id,),
                ).fetchall()
                missing = [
                    row["id"] for row in rows if row["relative_path"] not in seen
                ]
                if missing:
                    db.executemany(
                        "UPDATE film_assets SET state='missing' WHERE id=?",
                        [(asset_id,) for asset_id in missing],
                    )
        return {
            "root_id": root_id,
            "indexed_or_updated": indexed,
            "skipped": skipped,
            "errors": errors,
            "missing": len(missing),
            "hashing": hash_files,
        }

    def list_assets(self, root_id, query="", limit=200):
        limit = max(1,min(int(limit),500))
        sql = "SELECT id,relative_path,filename,extension,media_type,size_bytes,sha256,state FROM film_assets WHERE root_id=? AND state='indexed'"
        args = [root_id]
        if query.strip():
            sql += " AND (filename LIKE ? ESCAPE '!' OR relative_path LIKE ? ESCAPE '!')"
            term = "%" + query.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            args.extend([term,term])

        sql += " ORDER BY relative_path LIMIT ?"
        args.append(limit)
        with self._connect() as db:
            return [dict(r) for r in db.execute(sql,args).fetchall()]

    def duplicate_groups(self, root_id, limit=100):
        with self._connect() as db:
            rows = db.execute("""
              SELECT sha256,COUNT(*) AS copies,SUM(size_bytes) AS bytes,GROUP_CONCAT(relative_path,char(10)) AS paths
              FROM film_assets WHERE root_id=? AND state='indexed' AND sha256 IS NOT NULL
              GROUP BY sha256 HAVING COUNT(*)>1 ORDER BY SUM(size_bytes) DESC LIMIT ?
            """,(root_id,max(1,min(int(limit),200)))).fetchall()
            return [dict(r) for r in rows]

    def summary(self, root_id):
        with self._connect() as db:
            row = db.execute("""SELECT COUNT(*) AS assets,COALESCE(SUM(size_bytes),0) AS bytes,
              SUM(CASE WHEN state='missing' THEN 1 ELSE 0 END) AS missing,
              COUNT(DISTINCT sha256) AS unique_hashes FROM film_assets WHERE root_id=?""",(root_id,)).fetchone()
            return dict(row)

    def roots(self):
        with self._connect() as db:
            return [dict(r) for r in db.execute("SELECT id,path,label,created_at FROM film_roots ORDER BY label").fetchall()]

    def remove_root(self, root_id):
        """Revoke one registered project and delete only its catalogue metadata."""
        with self._connect() as db:
            cursor = db.execute("DELETE FROM film_roots WHERE id=?", (root_id,))
            return cursor.rowcount > 0
