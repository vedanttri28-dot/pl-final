"""What a headline is about, and which way it says the thing moved: fixed words only, nothing learned or guessed.

The rules of the equity research project (dashboard/macro.py), taken over as they are. A headline that does not settle its direction gets 0."""
import re

HIDE = re.compile(r"\bPL Cap(?:ital)?\b|Prabhudas|Lilladher|\bRam Modi\b", re.I)      # no broker's name in these parts, from any source
# id, name, group, words, link to config/drivers.json, rule driver, does the rule count the other way round, "when it rises", "when it falls"
_ = None
SUBJECTS = [
    ("oil", "Oil and fuel", "Oil and commodities", r"\bcrude\b|\bbrent\b|\bopec\b|jet fuel|\batf\b|\bpetrol\b|\bdiesel\b|windfall tax|\brefin(er|ers|ery|eries|ing)\b|\boil\b(?! palm)(?<!palm oil)(?<!edible oil)(?<!soya oil)(?<!soybean oil)(?<!cooking oil)(?<!mustard oil)", "oil", "brent", 0, "oil rises", "oil falls"),
    ("gulf", "The Gulf and shipping", "World", r"hormuz|red sea|\bsuez\b|\biran(ian)?s?\b|\bisrael\b|israeli (strikes?|forces|army|military|government|minister|pm)|\bgulf\b(?! of (mexico|america))|west asia|middle east|houthi\w*|tanker|freight rate|shipping (line|rate|cost|attack|risk)|\bopec\b(?=.*war)", "gulf", "geo_risk", 0, "the trouble grows", "the trouble eases"),
    ("war", "Wars and sanctions", "World", r"ukrain\w*|\brussia\w*|sanction\w*|\btaiwan\b|missile|airspace|\bnato\b|venezuela\w*|north korea|cease-?fire|military strike|border (clash|tension)", _, "geo_risk", 0, "tension rises", "tension eases"),
    ("magnets", "China and rare earths", "World", r"rare.?earths?|\bmagnets?\b|mofcom|china.{0,30}(export (curb|ban|control)s?)", "magnets", "china_export_curbs", 1, "supply eases", "supply tightens"),
    ("chips", "Chips and technology curbs", "World", r"\bchips? (curb|war|export|ban|smuggl|shortage|row|supply)\w*|semiconductors?|chip export", _, _, 0, _, _),
    ("tariffs", "US tariffs and trade deals", "World", r"\btariffs?\b|trade (deal|pact|truce|agreement|war|talks)|free.trade|section (232|301)|anti-?dumping|\b(import|customs|countervailing|safeguard) dut(y|ies)|export (duty|curbs)|\bfta\b|class 8", "tariffs", _, 0, "tariffs rise", "tariffs fall"),
    ("rupee", "The rupee", "Money and rates", r"\brupee\b|usd/?inr|forex reserve|fx reserve|currency market", "rupee", "inr_usd", 1, "the rupee strengthens", "the rupee weakens"),
    ("rates", "India’s interest rates", "Money and rates", r"repo rate|\brbi\b.{0,40}(rate|policy|minutes|mpc|liquidity|hike|cut|hold)|\bmpc\b|monetary policy|\bg-?secs?\b|india\w* bonds?|bond yields?|loan rates?|\bemis?\b", "rates", "repo", 0, "rates rise", "rates fall"),
    ("fed", "Rates abroad", "Money and rates", r"\bfed\b|federal reserve|\bfomc\b|\becb\b|european central bank|bank of (england|japan)|\bwarsh\b|treasury yields?|central banks|\bdollar\b", _, "us10y", 0, "rates abroad rise", "rates abroad fall"),
    ("flows", "Foreign money", "Money and rates", r"\bfiis?\b|\bfpis?\b|foreign (investors?|inflows?|outflows?|portfolio|funds)|global funds|\bfdi\b", _, "fii_flows", 0, "foreign money comes in", "foreign money leaves"),
    ("banks", "Banks and credit", "Money and rates", r"credit growth|bank (credit|lending|deposits)|banking (system|sector)|\bbad loans\b|\bnpas?\b|\bnbfcs?\b|deposit growth|vehicle (loans?|finance)|auto loans?", _, _, 0, _, _),
    ("inflation", "Prices in the shops", "Growth and spending", r"\binflation\b|\bcpi\b|\bwpi\b|wholesale prices|consumer prices|food prices", _, "cpi", 0, "inflation rises", "inflation falls"),
    ("growth", "Growth", "Growth and spending", r"\bgdp\b(?! ratio|[- ]per)|\biip\b|core sector|\bpmi\b|industrial (output|production)|factory (output|activity)|economic (growth|activity|recovery)|recession|\beconomy\b|manufacturing (activity|growth|output)", _, "gdp", 0, "growth picks up", "growth slows"),
    ("spending", "Household spending and pay", "Growth and spending", r"pay (panel|commission|hike)|consumer (spending|demand|confidence)|\bconsumption\b|unemployment|jobless|payrolls|income tax (cut|slab|relief|rebate)|festive (demand|sales)|wage (growth|hike)", _, "gdp", 0, "households spend more", "households spend less"),
    ("sales", "Vehicle sales", "Growth and spending", r"(auto|vehicle|car|suv|two-?wheeler|motorcycle|scooter|truck|tractor|commercial vehicle|passenger vehicle) (sales|demand|retail|registrations?|exports?|despatch(es)?|dispatch(es)?|output|production)|\bvahan\b|\bfada\b|\bsiam\b|auto(mobile)? (industry|sector|makers?|companies|exports?)|car ?makers?", _, "gdp", 0, "demand rises", "demand falls"),
    ("electric", "Electric vehicles", "Growth and spending", r"\belectric (vehicles?|scooters?|cars?|bus(es)?|trucks?|two)|e-?scooters?|\bevs?\b|battery (plant|cell|maker)|charging station|pm e-?drive", "electric", _, 0, "electric sales grow", "electric sales slow"),
    ("rain", "Rain and rural demand", "Growth and spending", r"\bmonsoon\b(?! pabrai)|rainfall|\bdrought\b|el ni[nñ]o|\brabi\b|\bkharif\b|rural (demand|india|wages|income)|\bmsp\b|foodgrain|crop (loss|output|damage)", "rain", "monsoon", 0, "rain and farm incomes improve", "rain and farm incomes worsen"),
    ("metals", "Metals", "Oil and commodities", r"\bcopper\b|\balumin(i)?um\b|\bsteel\b(?! (yourself|authority))|iron ore|\bnickel\b|\bzinc\b|\blead prices\b|\blme\b|metals? (prices?|rout|rally|index)|commodit(y|ies)", "metals", _, 0, "metals rise", "metals fall"),
    ("gold", "Gold and silver", "Oil and commodities", r"\bgold\b(?! (medal|loan|coast|standard))|\bsilver\b(?! (medal|screen))|\bbullion\b", _, "gold", 0, "gold rises", "gold falls"),
    ("gas", "Gas, coal and power", "Oil and commodities", r"natural gas|\blng\b|\bgas (prices?|slides|supply|field)|european gas|\bcoal\b(?! india)|power (demand|tariff|grid)|electricity|\bcng\b", _, "natgas", 0, "gas rises", "gas falls"),
    ("crops", "Crops and rubber", "Oil and commodities", r"\b(sugar|wheat|palm oil|edible oil|soya|cotton|corn|coffee|rice)\b (prices?|exports?|imports?|output|crop|stocks?|closes?|futures|duty)|natural rubber|rubber prices?", _, _, 0, _, _),
    ("rules", "Fuel and safety rules", "Government", r"\bcafe (norms?|iii|3)\b|bs-?(vii|7)\b|emission (norms?|rules?|standards?)|scrappage|\be20\b|\bethanol\b|flex.?fuel|\babs (rule|mandate|norm)|bharat ncap|vehicle (safety|scrapping)", "rules", _, 0, _, _),
    ("taxcut", "GST", "Government", r"\bgst\b(?!.*(evasion|raid|notice|demand order|officer|fraud))", "taxcut", "gst_change", 0, "the tax is cut", "the tax is raised"),
    ("budget", "Government spending", "Government", r"union budget|budget 20\d\d|fiscal deficit|government (spending|borrowing|revenue)|\bcapex (push|outlay|target)\b|(tax|gst) collections?|disinvest\w*|debt supply|state finances", _, "govt_capex", 0, "the government spends more", "the government spends less"),
    ("infra", "Roads, rail, ports and airports", "Government", r"\bhighways?\b|expressway|\bnhai\b|\bfastag\b|\btolls?\b|freight corridor|\brailways?\b|\bmajor ports?\b|\b(minor|sea|dry|cargo|container)? ?ports? (project|traffic|cargo|volumes?|operators?|authority)|air (traffic|travel)|\bairports?\b|\bairfares?\b|\bdgca\b|logistics (cost|policy|park)|warehous\w+|e-?way bills?|container (freight|traffic|shortage)", _, _, 0, _, _),
    ("policy", "New rules and laws", "Government", r"^(govt|government|centre|cabinet|india) (weighs|plans|eyes|extends|opens|imposes|approves?|seeks|clears|proposes|notifies|bans|allows|trims|mulls|looks|to (allow|ban|cut|ease|end|impose|launch|open|raise|scrap|tighten))|\bcabinet (approves?|clears|nod)|\bpli scheme\b|labour codes?|\bniti aayog\b|parliament(ary)? (passes|panel)|lok sabha (clears|passes)|rajya sabha (clears|passes)|\bsebi (proposes|plans|bars|tightens)", _, _, 0, _, _),
    ("mood", "The mood in markets", "Markets", r"\b(us|asian|european|global|world|emerging) (stocks?|markets?|equities|shares)\b|wall street|\bnasdaq\b|s&p 500|\bdow jones\b|\bkospi\b|\bnikkei\b|\bhang seng\b|\b(sensex|nifty)\b(?! (it|metal|auto|pharma|bank|fmcg) )|\bequities\b|markets? (fall|falls|rise|rises|rally|slump|rebound|sentiment|crash)|bear market|bull market|\bvix\b|market cap-to-gdp", _, "global_risk_off", 0, "fear rises", "fear fades"),
]
S = {x[0]: x for x in SUBJECTS}
RX = {x[0]: re.compile(x[3], re.I) for x in SUBJECTS}
# stock tips, single-company corporate actions and money advice are not macro news
SMALL = re.compile(r"\brich(es|est)\b|\bipos?\b|\bgmp\b|listing gains?|\bdividends?\b|buy-?back|bonus (issue|share)|stock split|record date|target price|price target|broker.?s call|\bbuy or sell\b|should (you|investors)|stocks? (to|picks?)\b|top picks|\bshares? (of|price|jump|surge|fall|rise|slip|gain|drop|tank|rall|soar|decline|react|crash|down|up|hit|settle|close|end|retreat|zoom|plunge)|share price|stock (surg|jump|crash|rocket|fall|rall|ris|price|in focus|slip|drop|tank|zoom)|stocks (surg|flashing|that)|52-week|multibagger|upper circuit|lower circuit|\bq[1-4] (results?|profit|earnings)|net profit|block deals?|\bbags?\b.{0,40}\border|crore order|personal loan|credit card|\bfd rates?\b|mutual funds?|\bsips?\b|retire(ment|d)?\b|astrolog|horoscope|bank holiday|holiday list|trading hours|market open on|net worth|salary|box office|\bvideo$|quiz|bitcoin|crypto|smallcap|midcap|\bstake\b|cyberattack|cyber-attack|ncl[at]t?\b|warren buffett|relief fund|market holiday|\bprays?\b|in (pictures|photos)|(stock|commodity) markets? closed|holiday today|\bplots?\b|purity|goldsense|shares? pop|\bhero\b(?! motocorp)|check (fuel )?rates in|\btop \d+ [\w ]*(cars?|suvs?|bikes?|scooters?)\b|ski resort|on-the-spot fine|ticket checker|\bposters?\b|shoot \w+-year-old|speaks out over", re.I)
FOREIGN = re.compile(r"\b(fed|ecb|european|us|u\.s\.|american?|uk|britain|bank of|japan\w*|china\w*|chinese|turkey|euro)\b", re.I)
HOME = re.compile(r"\b(india\w*|rbi|mpc|repo|crore|lakh|rupee|nifty|sensex|sebi|malhotra|bharat)\b", re.I)
AHEAD = re.compile(r"\b(may|could|might|likely|forecasts?|outlook|expect\w*|will|if|bets?|ahead of|to (rise|fall|reach|hit|stay|hover)|by 20\d\d|in 20(2[7-9]|3\d)|next year|why|how|can|calls? for|urges?|demands?|unlikely|link|sees|weighs|mulls)\b|\?", re.I)
UP = re.compile(r"\b(ris(e|es|ing)|rose|surg\w+|jump\w*|climb\w*|gains?|gained|gaining|spik\w+|soar\w*|rall(y|ies|ied)|higher|hik(e|es|ed)|rais(e|es|ed|ing)|strengthen\w*|firms? up|rebound\w*|recover(s|ed|y)?|(?<!from )record high|accelerat\w+|picks? up|grow(s|n|ing)?|grew|top(s|ped)|eight-week high|expand\w*)\b", re.I)
DOWN = re.compile(r"\b(falls?|fell|falling|fallen|drop(s|ped|ping)?|slips?|slipped|slid(e|es|ing)?|slump\w*|eas(e|es|ed|ing)|cuts?|lower(s|ed)?|declin\w+|weak(ens?|ened|er|ening)?|plung\w+|sinks?|sank|cool(s|ed|ing)?|dips?|dipped|retreat\w*|slow(s|ed|er|ing)?|loss(es)?|lost|tumbl\w+|trim(s|med)?|shrink\w*|contract(ed|ing)|contracts(?! (for|with|worth|to))|rout|lows?|down)\b", re.I)
OWN = {      # subjects whose direction is not a price: words that push it up, words that push it down
    "gulf": (r"attack\w*|strikes?\b|struck|seiz\w*|escalat\w*|closure|blockade|mines\b|hits?\b|threat(s|ens|ened)? (of|to)|lying|erratic", r"cease-?fire|truce|\beas(e|es|ing)\b|reced\w*|resum\w*|reopen\w*|rules? out|no immediate|little sign|offset|peace"),
    "war": (r"attack\w*|strikes?\b|invad\w*|escalat\w*|sanctions?\b(?! relief)|missile|closure|clash", r"cease-?fire|truce|peace|lifts?\b|eas(e|es|ing)\b|relief"),
    "magnets": (r"truce|resum\w*|eas(e|es|ing)\b|approv\w*|relax\w*|new sources|lifts?\b", r"curbs?|bans?\b|restrict\w*|controls?|snags?|shortage|scarc\w*|weapon"),
    "tariffs": (r"impos\w*|announces? \d+%|hik(e|es|ed)|raises?|threat\w*|slaps?|new dut(y|ies)", r"\brelief\b|cuts?\b|truce|lower\w*|remov\w*|scrap(s|ped)|sign(s|ed)?\b|duty-free|exempt\w*"),
    "rain": (r"above.normal|good (rain|monsoon)|surplus|bumper|record (sowing|output|crop)|revive\w*|normal monsoon", r"drought|deficit|deficien\w*|below.normal|el ni|loss\w*|damage|failed"),
    "taxcut": (r"\bcuts?\b|lower\w*|reduc\w*|exempt\w*|slash\w*", r"\bhik(e|es|ed)|rais(e|es|ed)|higher"),
    "flows": (r"inflows?|absorb|pour\w*|buy(ers|ing)?\b|return\b", r"outflows?|sell(ing|-off|ers)?\b|pull\w*|exit\w*|cash out|dump\w*"),
    "mood": (r"\bfall\w*|\bfell|slump\w*|drop\w*|crash\w*|slip\w*|sour\w*|sell-?off|caution", r"rebound\w*|ris(e|es|ing)|gain\w*|rall\w*|higher|boost|snap"),
}
OWN = {k: (re.compile(a, re.I), re.compile(b, re.I)) for k, (a, b) in OWN.items()}
ENDED = re.compile(r"\b(cease-?fire|truce|peace (deal|talks))\b[^,;:]{0,20}\b((ends?|ended|breaks? down|broken|over)(?=\s*(as|after|when|with|amid|in|on|[,;:.]|$))|collaps\w*|expir\w*|violat\w*|shattered)", re.I)      # a truce that is over is the opposite of a truce
STUCK = re.compile(r"\bno (serious|clear|sign|progress|breakthrough|real|major)\b|\bfail(s|ed)? to\b", re.I)
CUT = re.compile(r"\b(?:as|while|after|amid|but|on|and|despite|since|because|over|with)\b|[;:,?!–—|]", re.I)


def about(text):
    """The subjects of a headline, the one named first at the front: [(id, match)]. Empty when it is not macro news."""
    if SMALL.search(text) or HIDE.search(text):
        return []
    hit = {k: m for k, rx in RX.items() if (m := rx.search(text))}
    if "rates" in hit and FOREIGN.search(text) and not HOME.search(text):       # another country's rate decision is not the RBI's
        hit.setdefault("fed", hit["rates"])
        del hit["rates"]
    if "inflation" in hit and FOREIGN.search(text) and not HOME.search(text):   # nor is its inflation India's
        hit.setdefault("fed", hit["inflation"])
        del hit["inflation"]
    if "fed" in hit and "rupee" in hit and not re.search(r"\b(fed|ecb|federal reserve)\b", text, re.I):      # 'rupee against the dollar' is about the rupee
        del hit["fed"]
    if "tariffs" in hit and re.search(r"telecom|airtel|\bjio\b|mobile (tariff|plan)|power tariff|electricity", text, re.I):
        del hit["tariffs"]
    if "gulf" in hit and "war" in hit and not re.search(r"hormuz|red sea|iran|israel|gulf|west asia|middle east|houthi", text, re.I):
        del hit["gulf"]
    if "flows" in hit and FOREIGN.search(text) and not HOME.search(text):
        del hit["flows"]
    if "gold" in hit and "metals" in hit and not re.search(r"copper|alumin|steel|iron ore|zinc|nickel", text, re.I):
        del hit["metals"]
    if "growth" in hit and len(hit) > 1 and hit["growth"].group(0).lower() == "economy":
        del hit["growth"]
    if "rain" in hit and re.search(r"\b(dead|killed|dies)\b", text, re.I) and not HOME.search(text):      # a flood abroad is not India's monsoon
        del hit["rain"]
    if len(hit) > 1:
        hit.pop("policy", None)
        hit.pop("mood", None) if len(hit) > 2 else None
    return sorted(hit.items(), key=lambda x: x[1].start())[:3]


def way(k, text, m):
    """+1 when the headline says the subject rose (in the sense of SUBJECTS), -1 when it says it fell, 0 when it does not settle it."""
    if not S[k][7]:
        return 0
    cuts = [c.span() for c in CUT.finditer(text) if c.end() <= m.start() or c.start() >= m.end()]
    a, z = max((e for _, e in cuts if e <= m.start()), default=0), min((s for s, _ in cuts if s >= m.end()), default=len(text))
    near = text[a:z]
    if AHEAD.search(near) or re.search(r"\bfails?\b|\bdenies\b|\brules? out\b(?!.*immediate)", near, re.I) and k == "tariffs":
        return 0
    if k in ("rates", "fed") and (r := bool(re.search(r"rate hikes?|(hik|rais)(e|es|ed|ing) (interest |policy |repo )?rates?", text, re.I)) - bool(re.search(r"rate cuts?|(cut|cuts|cutting|lowers?|lowered) (interest |policy |repo )?rates?", text, re.I))):
        return 0 if re.search(r"\b(bets?|poised|outlook|may|could|might|expect\w*|likely|odds|hopes?|will|if|why|how|calls? for|case for|ahead of|review)\b|\?", text, re.I) else r
    if k in ("war", "gulf", "tariffs", "magnets"):
        if ENDED.search(text):
            return -1 if k == "magnets" else 1
        if STUCK.search(text):
            return 0
    if k == "fed" and re.search(r"inflation|cpi|prices", m.group(0), re.I):
        return 0                                                                # what another country's prices did is not yet what its rates did
    if k in OWN:
        up, down = (bool(r.search(text if k in ("gulf", "magnets") else near)) for r in OWN[k])
    else:
        up, down = bool(UP.search(near)), bool(DOWN.search(near))
    r = up - down
    if k == "fed" and re.search(r"dollar", m.group(0), re.I) or k == "gas" and not re.search(r"gas|lng", m.group(0), re.I) or k == "oil" and re.search(r"refin|windfall", m.group(0), re.I):
        return 0                                                                # a firm dollar is not a rate decision, and coal at the power plants is not a price
    if k in ("oil", "gas", "metals", "gold") and re.search(r"\b(stocks|inventor\w+|revenues?|imports?|exports?|output|sales|profits?|investments?|expand\w*|demand|discover\w*)\b", near, re.I):
        return 0                                                                # about how much there is of it or who sells it, not about its price
    if k == "rates" and re.search(r"bonds", m.group(0), re.I) and "yield" not in near.lower():
        return -r                                                               # bonds lose when rates rise
    return r
