import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from sqlalchemy import text
from vs_tool.f4.analysis import _get_engine

def check(ags):
    engine = _get_engine()
    with engine.connect() as conn:
        try:
            c = conn.execute(text("select count(*) from verkehr.accident_records where ags = :a"), {'a': ags}).scalar()
            print(f"count for ags={ags}: {c}")
        except Exception as e:
            print('error:', e)

if __name__ == '__main__':
    import sys
    ags = sys.argv[1] if len(sys.argv) > 1 else None
    check(ags)
