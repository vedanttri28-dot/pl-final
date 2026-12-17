"""Fund-house providers for the PL Capital Dashboard.

icici: the original dashboard (data.py / engine.py, holdings Excel). Unchanged.
sbi:   SBI Life ULIP funds, parsed from SBI Life's monthly ULIP newsletters (sbi_life.py).
"""
PROVIDERS = {
    "icici": dict(name="ICICI Prudential Life", short="ICICI Pru Life",
                  accent=["#B02A2F", "#004A80", "#EEEFE2", "#CFDAE5", "#E06336"]),
    "sbi": dict(name="SBI Life", short="SBI Life",
                accent=["#003DA5", "#CC0000", "#FFFFFF"]),
}
