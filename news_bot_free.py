"""Kostenloser Börsen-News-Bot: RSS-Feeds + Stichwort-Regeln -> Telegram.
Keine KI, keine API-Kosten. Jede News kommt als einzelne Nachricht mit Hinweisen."""
import os
import re
import json
import time
import calendar
import datetime
import feedparser
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
WATCHLIST = [w.strip() for w in os.environ.get("WATCHLIST", "").split(",") if w.strip()]
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or ""
GEMINI_MODEL = os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash"

SEEN_FILE = "seen.json"
MAX_PER_RUN = 10        # maximal so viele Nachrichten pro Lauf
MAX_AGE_HOURS = 24      # ältere Meldungen werden ignoriert

# Feeds, die nicht mehr funktionieren, werden automatisch übersprungen.
FEEDS = [
    ("Tagesschau Wirtschaft", "https://www.tagesschau.de/wirtschaft/index~rss2.xml"),
    ("Tagesschau Ausland", "https://www.tagesschau.de/ausland/index~rss2.xml"),
    ("Spiegel Wirtschaft", "https://www.spiegel.de/wirtschaft/index.rss"),
    ("Spiegel", "https://www.spiegel.de/schlagzeilen/index.rss"),
    ("Heise", "https://www.heise.de/rss/heise-atom.xml"),
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"),
    ("CNBC Finance", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"),
    ("Coindesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("TechCrunch KI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
]

RULES = [
    {"key": "war", "icon": "🔴", "name": "Eskalation / Krieg",
     "pattern": r"krieg|\bwar\b|angriff|attack|invasion|eskalat|escalat|raket|missile|airstrike|luftangriff|offensive|bombard|militärschlag|drone strike|drohnenangriff",
     "hint": "Eskalationen treiben oft Öl, Gas und Gold nach oben, stützen Rüstungsaktien und belasten Börsen, Airlines und Reiseaktien. BTC schwankt kurzfristig oft stark."},
    {"key": "peace", "icon": "🟢", "name": "Entspannung / Frieden",
     "pattern": r"waffenstillstand|ceasefire|truce|friedensgespräch|peace talks?|peace deal|friedensabkommen|kriegsende|end of (the )?war|waffenruhe",
     "hint": "Entspannung drückt oft Öl-, Gas- und Goldpreise, stützt Börsen und Risiko-Anlagen (auch BTC). Rüstungsaktien geraten oft unter Druck."},
    {"key": "energy", "icon": "🛢️", "name": "Öl / Gas / Energie",
     "pattern": r"opec|ölpreis|oil price|crude|brent|gaspreis|gas price|\blng\b|pipeline|erdgas|natural gas|hormuz|oil output",
     "hint": "Steigende Energiepreise belasten oft Inflation, Industrie und Airlines und nützen Öl- und Gaskonzernen. Fallende Preise wirken meist umgekehrt."},
    {"key": "rates", "icon": "🏦", "name": "Zinsen / Notenbanken",
     "pattern": r"\bfed\b|federal reserve|\bezb\b|\becb\b|zinsentscheid|zinssenk|zinserhöh|rate cut|rate hike|interest rate|leitzins|powell|lagarde|bank of england|bank of japan|notenbank|central bank",
     "hint": "Zinssenkungen stützen meist Aktien, Tech und BTC. Zinserhöhungen oder lange hohe Zinsen belasten sie meist."},
    {"key": "macro", "icon": "📊", "name": "Konjunktur / Inflation",
     "pattern": r"inflation|\bcpi\b|rezession|recession|arbeitsmarkt|jobs report|payrolls|arbeitslosen|unemployment|\bbip\b|\bgdp\b|konjunktur|insolvenz",
     "hint": "Schwache Daten schüren Rezessionssorgen (Börsen oft schwächer), machen aber Zinssenkungen wahrscheinlicher. Hohe Inflation spricht eher für höhere Zinsen."},
    {"key": "trade", "icon": "🚧", "name": "Zölle / Sanktionen",
     "pattern": r"zoll|zölle|tariff|sanktion|sanction|exportverbot|export ban|export control|handelskrieg|trade war|embargo",
     "hint": "Zölle und Sanktionen belasten oft Exportwerte, Lieferketten und Börsen und können Rohstoffpreise bewegen."},
    {"key": "ai", "icon": "🤖", "name": "KI / Technologie",
     "pattern": r"\bki\b|künstliche intelligenz|artificial intelligence|\bai\b|openai|anthropic|nvidia|chatgpt|\bgpt|gemini|\bllm|halbleiter|semiconductor|chipherstell|chipmaker|chip export|chip-export",
     "hint": "KI-Meldungen bewegen oft Chip-, Tech- und Cloud-Aktien (z. B. Nvidia, Halbleiter). Durchbrüche stützen meist die Anbieter und können Konkurrenten unter Druck setzen."},
    {"key": "crypto", "icon": "₿", "name": "Bitcoin / Krypto",
     "pattern": r"bitcoin|\bbtc\b|krypto|crypto|ethereum|\betf\b|stablecoin|binance|coinbase",
     "hint": "Regulierung, ETF-Zuflüsse und große Verkäufe bewegen BTC kurzfristig stark. Zuflüsse wirken meist stützend, Verbote oder Hacks belasten."},
    {"key": "corp", "icon": "🏢", "name": "Unternehmen",
     "pattern": r"quartalszahl|earnings|gewinnwarnung|profit warning|umsatzwarnung|übernahme|takeover|acquisition|dividend|guidance",
     "hint": "Zahlen und Prognosen bewegen die betroffene Aktie oft deutlich. Gewinnwarnungen meist negativ, übertroffene Erwartungen meist positiv."},
    {"key": "crash", "icon": "📉", "name": "Starke Kursbewegung",
     "pattern": r"crash|kurssturz|sell-?off|plunge|plummet|einbruch|börsenbeben|panik|rekordhoch|record high|all-time high|allzeithoch",
     "hint": "Hohe Volatilität: Nachrichtenlage und Quellen genau prüfen."},
    {"key": "event", "icon": "⚠️", "name": "Katastrophe / Cyberangriff",
     "pattern": r"erdbeben|earthquake|hurrikan|hurricane|pandemie|pandemic|cyberangriff|cyberattack|hackerangriff|blackout|stromausfall|outbreak",
     "hint": "Katastrophen und Cyberangriffe können Lieferketten, Versicherer und betroffene Branchen belasten."},
]
for r in RULES:
    r["re"] = re.compile(r["pattern"], re.IGNORECASE)

# Wörter, die auf Anzeichen / Frühwarnungen hindeuten (noch nicht eingetreten)
EARLY = re.compile(
    r"talks|tensions?|warns?|threat|droh|warnt|spannung|mobiliz|gerücht|rumou?r|"
    r"reportedly|sources say|verhandl|negotiat|ultimatum|fears?|sorge|befürcht|considers?|erwägt",
    re.IGNORECASE,
)


def load_seen():
    try:
        with open(SEEN_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(seen[-3000:], f)


def entry_age_ok(entry):
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return True
    age = time.time() - calendar.timegm(t)
    return age < MAX_AGE_HOURS * 3600


def analyze(title, desc):
    text = f"{title} {desc[:200]}"
    matched = [r for r in RULES if r["re"].search(text)]
    keys = {r["key"] for r in matched}
    if "peace" in keys:
        matched = [r for r in matched if r["key"] != "war"]
    watch = [w for w in WATCHLIST if re.search(re.escape(w), text, re.IGNORECASE)]
    early = bool(EARLY.search(title))
    return matched, watch, early


def ai_assess(items):
    """Eine einzige Anfrage an die kostenlose Gemini-API für alle News dieses Laufs."""
    if not GEMINI_API_KEY or not items:
        return {}
    lines = [f"{i}. [{it['source']}] {it['title']} - {it['desc'][:300]}" for i, it in enumerate(items, 1)]
    prompt = (
        "Du bist ein vorsichtiger Analyst für Finanznachrichten. Zu jeder der folgenden News "
        "schreibe 2-3 kurze Sätze auf Deutsch: Welche Märkte (z. B. Öl, Gas, Gold, Zinsen, "
        "Aktien-Branchen, Bitcoin und diese Aktien: " + (", ".join(WATCHLIST) or "keine") + ") "
        "könnten wie betroffen sein und warum? Benutze immer den Konjunktiv (könnte, dürfte). "
        "Wenn es nur Anzeichen oder Gerüchte sind, sage das. Gib keine Kauf- oder Verkaufsempfehlung. "
        "Wenn kein klarer Marktbezug erkennbar ist, schreibe: Kein klarer Marktbezug.\n"
        'Antworte nur mit einem JSON-Array: [{"nr": 1, "einschaetzung": "..."}]\n\n'
        + "\n".join(lines)
    )
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
            headers={"x-goog-api-key": GEMINI_API_KEY},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"},
            },
            timeout=120,
        )
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return {int(d["nr"]): d["einschaetzung"] for d in json.loads(text)}
    except Exception as e:
        print(f"KI-Einschätzung fehlgeschlagen, nutze feste Hinweise: {e}")
        return {}


def build_message(it, assessment=None):
    icons = "".join(r["icon"] for r in it["matched"]) or "📌"
    lines = [f"{icons} {it['title']}", f"Quelle: {it['source']}", ""]
    if it["early"]:
        lines.append("⚠️ Anzeichen / Frühwarnung, noch unsicher")
    if it["watch"]:
        lines.append("📌 Deine Watchlist: " + ", ".join(it["watch"]))
    if it["early"] or it["watch"]:
        lines.append("")
    if assessment:
        lines.append("🧠 Mögliche Marktauswirkung (KI, unsicher):")
        lines.append(assessment)
    else:
        lines.append("💡 Hinweise:")
        for r in it["matched"]:
            lines.append(f"• {r['name']}: {r['hint']}")
        if not it["matched"] and it["watch"]:
            lines.append("• Meldung zu einem Wert auf deiner Watchlist.")
    lines += ["", it["link"]]
    return "\n".join(lines)


def send_telegram(text):
    r = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": text[:4000], "disable_web_page_preview": True},
        timeout=30,
    )
    r.raise_for_status()


def main():
    seen = load_seen()
    seen_set = set(seen)
    candidates, titles_done = [], set()

    for source, url in FEEDS:
        try:
            feed = feedparser.parse(url, agent="Mozilla/5.0 (news-bot)")
        except Exception as e:
            print(f"Feed-Fehler {source}: {e}")
            continue
        for e in feed.entries[:40]:
            uid = e.get("id") or e.get("link")
            title = (e.get("title") or "").strip()
            if not uid or not title or uid in seen_set:
                continue
            seen_set.add(uid)
            seen.append(uid)
            if not entry_age_ok(e):
                continue
            norm = re.sub(r"[^a-z0-9]", "", title.lower())[:40]
            if norm in titles_done:
                continue
            titles_done.add(norm)
            desc = re.sub(r"<[^>]+>", " ", e.get("summary", ""))
            matched, watch, early = analyze(title, desc)
            if not matched and not watch:
                continue
            score = len(matched) + 3 * len(watch) + (1 if early else 0)
            candidates.append((score, {
                "title": title, "source": source, "link": e.get("link", ""), "desc": desc.strip(),
                "matched": matched, "watch": watch, "early": early,
            }))

    candidates.sort(key=lambda x: x[0], reverse=True)
    top = [c for _, c in candidates[:MAX_PER_RUN]]
    assessments = ai_assess(top)
    for i, item in enumerate(top, 1):
        send_telegram(build_message(item, assessments.get(i)))
        time.sleep(1)
    print(f"{len(candidates)} relevante News gefunden, {len(top)} gesendet.")
    save_seen(seen)


if __name__ == "__main__":
    main()
              
