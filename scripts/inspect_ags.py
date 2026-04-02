from vs_tool.f4.analysis import _get_engine
from sqlalchemy import text

def sample():
    engine = _get_engine()
    with engine.connect() as conn:
        try:
            total = conn.execute(text("select count(*) from verkehr.accident_records")).scalar()
        except Exception as e:
            print('DB query error:', e)
            return
        print('total rows in accident_records:', total)
        try:
            rows = conn.execute(text("select distinct ags from verkehr.accident_records where ags is not null limit 50")).fetchall()
            print('sample distinct ags (up to 50):')
            for r in rows:
                print(r[0])
        except Exception as e:
            print('could not query distinct ags:', e)

if __name__ == '__main__':
    sample()
