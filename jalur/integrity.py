"""Public release seal, separate from private historical chain-of-custody."""
import hashlib,json,os
from pathlib import Path
import duckdb
ROOT=Path(__file__).resolve().parents[1]
RAW=ROOT/'data/raw'
AUDIT=ROOT/'audit'
PACKAGE=ROOT/'jalur'
OUT=ROOT/'data/derived'
SCHEMA='2.0.0'
class IntegrityError(RuntimeError):pass
def check(condition,message):
    if not condition:raise IntegrityError(message)
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def stamp(path):
    s=path.stat();return(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_mode)
def verify(path,digest,readonly=False):
    check(path.is_file() and not path.is_symlink(),'Missing or linked file')
    check(sha(path)==digest,'Changed release bytes')
def verify_release():
    items=json.loads((ROOT/'PUBLIC_RELEASE_MANIFEST.json').read_text())
    for rel,digest in items.items():
        p=ROOT/rel;check(p.resolve().is_relative_to(ROOT),'Path outside release');verify(p,digest)
    return len(items)
def load(out=OUT):
    verify_release()
    root=Path(out)
    files=json.loads((ROOT/'PUBLIC_RELEASE_MANIFEST.json').read_text())
    db=root/'portable.duckdb'
    return db,json.loads((root/'public_manifest.json').read_text()),{ROOT/r:stamp(ROOT/r) for r in files if r.startswith('data/') or r=='jalur/metrics.json'}
def connect(path,readonly=True):
    check(Path.cwd()==ROOT,'Launch from release root')
    check(readonly,'Public DB cannot be written')
    db=duckdb.connect(str(path),read_only=True,config={'threads':1,'memory_limit':'150MB','max_temp_directory_size':'180MB','temp_directory':'/tmp/jalur-od-spill','autoload_known_extensions':False,'autoinstall_known_extensions':False,'preserve_insertion_order':False})
    # Restrict external reads to frozen published input Parquet files.
    db.execute('SET allowed_paths=?',[[str(q) for p in RAW.glob('*.parquet') for q in (p,p.relative_to(ROOT))]])
    db.execute('SET enable_external_access=false')
    db.execute('SET lock_configuration=true')
    return db
