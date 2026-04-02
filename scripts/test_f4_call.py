from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from vs_tool.f4 import analysis
import traceback

def run():
    try:
        start = analysis._normalize_date_input('2023')
        end = analysis._normalize_date_input('2024')
        bbox = (50.4,8.5,50.6,8.7)
        print('calling extract_monthly_counts with', start, end, bbox)
        df = analysis.extract_monthly_counts(start_date=start, end_date=end, bbox=bbox, admin_region=None, ags=None)
        print('OK rows:', len(df))
        if not df.empty:
            print(df.head().to_csv())
        print('computing yoy and yearly and kpis and saving outputs...')
        monthly = analysis.compute_yoy_and_change_rates(df)
        yearly = analysis.compute_yoy_yearly(monthly)
        kpis = analysis.compute_dashboard_kpis(monthly, bbox=bbox)
        paths = analysis.save_outputs(monthly, yearly, kpis)
        print('saved outputs:', paths)
    except Exception as e:
        print('ERROR during call:')
        traceback.print_exc()

if __name__ == '__main__':
    run()
