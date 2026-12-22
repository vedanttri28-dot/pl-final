"""Fund-house providers for the PL Capital Dashboard.

icici: the original dashboard (data.py / engine.py, holdings Excel). Unchanged.
sbi:   SBI Life ULIP funds, parsed from SBI Life's monthly ULIP newsletters (sbi_life.py).
invesco: Invesco Mutual Fund equity schemes, from its factsheets and full monthly portfolios (invesco.py).
"""
PROVIDERS = {
    "icici": dict(name="ICICI Prudential Life", short="ICICI Pru Life",
                  accent=["#B02A2F", "#004A80", "#EEEFE2", "#CFDAE5", "#E06336"]),
    "sbi": dict(name="SBI Life", short="SBI Life",
                accent=["#003DA5", "#CC0000", "#FFFFFF"]),
    # Invesco brand blue and navy (verified), with a deep purple secondary for the white/purple look
    "invesco": dict(name="Invesco Mutual Fund", short="Invesco MF",
                    accent=["#000AD2", "#5B2C83", "#FFFFFF", "#000078"]),
}

# AMCs onboarded through the standard adapter carry their accent in providers/amc_registry.py
from providers.amc_registry import AMCS as _AMCS  # noqa: E402
for _id, _c in _AMCS.items():
    PROVIDERS.setdefault(_id, dict(name=_c["house"], short=_c["short"], accent=_c["accent"]))
