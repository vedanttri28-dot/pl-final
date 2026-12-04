# PL Alpha Radar

Institutional sales dashboard built on 10 months of mutual fund holdings.

Shows, for each fund manager, what they bought and sold month by month and how
far each position sits from the benchmark index, so a sales desk can see who to
call and what to pitch.

## Run it locally

    pip install -r requirements.txt
    streamlit run app.py

## Files

- `app.py` - the dashboard
- `icici_data.csv` - holdings data, must sit next to app.py
- `requirements.txt` - what the server needs to install
