from sovereign_core.film_library import FilmLibrary, FilmLibraryError

def test_indexes_in_place_and_skips_unchanged_assets(tmp_path):
    project=tmp_path/"Mmutla"; project.mkdir()
    (project/"scene01.py").write_text("print('scene')")
    (project/"voice.wav").write_bytes(b"audio")
    lib=FilmLibrary(tmp_path/"workspace"/"film-library.sqlite3")
    root=lib.add_root(project,"Mmutla Matshwara Tsela!")
    assert lib.scan(root["id"])["indexed_or_updated"]==2
    assert lib.scan(root["id"])["indexed_or_updated"]==0
    assert lib.summary(root["id"])["assets"]==2
    assert (project/"scene01.py").exists()

def test_search_and_duplicate_detection(tmp_path):
    project=tmp_path/"Film"; project.mkdir()
    (project/"audio-a.wav").write_bytes(b"same")
    (project/"audio-b.wav").write_bytes(b"same")
    lib=FilmLibrary(tmp_path/"index.db"); root=lib.add_root(project)
    lib.scan(root["id"])
    assert len(lib.list_assets(root["id"],"audio"))==2
    assert lib.duplicate_groups(root["id"])[0]["copies"]==2

def test_skips_cache_directories(tmp_path):
    project=tmp_path/"Film"; project.mkdir()
    cache=project/"__pycache__"; cache.mkdir()
    (cache/"junk.py").write_text("ignored")
    lib=FilmLibrary(tmp_path/"index.db"); root=lib.add_root(project)
    lib.scan(root["id"])
    assert lib.list_assets(root["id"])==[]

def test_rejects_missing_root(tmp_path):
    lib=FilmLibrary(tmp_path/"index.db")
    try: lib.add_root(tmp_path/"missing")
    except (FilmLibraryError, FileNotFoundError): pass
    else: raise AssertionError("Missing roots must be rejected")
