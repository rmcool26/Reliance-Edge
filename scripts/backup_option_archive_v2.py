from __future__ import annotations
import argparse, csv, gzip, hashlib, json, sqlite3, io
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/"data"/"v2"/"research.db"


def export_and_backup(day:str)->dict:
    date.fromisoformat(day)
    if not DB.exists():
        raise FileNotFoundError(f"V2 research database not found: {DB}")
    # Apply additive V2 schema migrations and classify older pre-session captures before exporting.
    sys.path.insert(0, str(ROOT))
    from v2.storage import ResearchStore
    ResearchStore(str(DB))
    export_dir=ROOT/"data"/"v2"/"exports"; backup_dir=ROOT/"data"/"v2"/"backups"
    export_dir.mkdir(parents=True,exist_ok=True); backup_dir.mkdir(parents=True,exist_ok=True)
    csv_path=export_dir/f"option_quotes_{day}.csv.gz"
    backup_path=backup_dir/f"research_{day}.db"
    manifest_path=export_dir/f"option_quotes_{day}.json"
    con=sqlite3.connect(DB,timeout=30); con.row_factory=sqlite3.Row
    query="SELECT * FROM forward_option_quotes WHERE substr(observed_at,1,10)=? ORDER BY observed_at,symbol,instrument_key"
    count=0
    # Stable gzip header (mtime=0, no embedded filename) makes the CSV hash reproducible
    # when the same rows are exported again.
    with csv_path.open("wb") as raw_file:
        with gzip.GzipFile(filename="",mode="wb",fileobj=raw_file,mtime=0) as gz_file:
            with io.TextIOWrapper(gz_file,encoding="utf-8",newline="") as handle:
                writer=None
                for row in con.execute(query,(day,)):
                    if writer is None:
                        writer=csv.DictWriter(handle,fieldnames=list(row.keys()))
                        writer.writeheader()
                    writer.writerow(dict(row)); count+=1
    if count==0:
        csv_path.unlink(missing_ok=True)
    stats={}
    for row in con.execute("""SELECT symbol,COUNT(*) AS rows,
        COUNT(DISTINCT observed_at) AS snapshots,
        COUNT(DISTINCT instrument_key) AS contracts,
        SUM(CASE WHEN bid_ask_status='TWO_SIDED_VALID' THEN 1 ELSE 0 END) AS two_sided_book,
        SUM(CASE WHEN bid_ask_status!='TWO_SIDED_VALID' THEN 1 ELSE 0 END) AS invalid_or_incomplete_book,
        SUM(CASE WHEN bid_ask_status='TWO_SIDED_VALID' AND session_status='REGULAR_SESSION' THEN 1 ELSE 0 END) AS regular_session_two_sided,
        SUM(CASE WHEN session_status LIKE '%LEGACY%' OR session_status IN ('DIAGNOSTIC_OVERRIDE','REST_REGULAR_SESSION','OUTSIDE_SESSION_DIAGNOSTIC') THEN 1 ELSE 0 END) AS legacy_or_diagnostic
        FROM forward_option_quotes WHERE substr(observed_at,1,10)=? GROUP BY symbol ORDER BY symbol""",(day,)):
        stats[row["symbol"]]=dict(row)
    destination=sqlite3.connect(backup_path)
    try:
        con.backup(destination)
    finally:
        destination.close(); con.close()
    csv_hash=hashlib.sha256(csv_path.read_bytes()).hexdigest() if csv_path.exists() else None
    backup_hash=hashlib.sha256(backup_path.read_bytes()).hexdigest()
    manifest={"date":day,"records":count,"symbols":stats,
        "csv_gzip":str(csv_path.relative_to(ROOT)) if count else None,"csv_sha256":csv_hash,
        "database_backup":str(backup_path.relative_to(ROOT)),"database_backup_sha256":backup_hash,
        "source_timestamp_note":"Rows with quote_timestamp_basis=UPSTOX_V3_CURRENTTS use the Upstox Market Data Feed V3 event timestamp; REST_REGULAR_SESSION/legacy rows use local REST capture time only and are not exchange-timestamped execution evidence."}
    manifest_path.write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    return manifest


def main():
    p=argparse.ArgumentParser(description="Export daily V2 option quotes and create a consistent SQLite backup")
    p.add_argument("--date",default=datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),help="IST capture date YYYY-MM-DD")
    args=p.parse_args()
    result=export_and_backup(args.date)
    print(json.dumps(result,indent=2))

if __name__=="__main__": main()
