#!/usr/bin/env python3
"""Pobiera dane ze strony parafii (ogłoszenia, aktualności, godziny Mszy) do plików JSON w głównym katalogu."""
import datetime as dt
import json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html import unescape
from html.entities import html5
from html.parser import HTMLParser

_XML_BUILTIN = {"amp", "lt", "gt", "apos", "quot"}
_ENT_RE = re.compile(rb"&([a-zA-Z][a-zA-Z0-9]*);")

def _fix_entities(raw: bytes) -> bytes:
    """Kanały WordPressa używają encji HTML (np. &nbsp;, &rsquo;), których XML nie zna
    i które powodują błąd "undefined entity" w ET.fromstring. Zamieniamy je na znaki Unicode."""
    def repl(m):
        name = m.group(1).decode("ascii", "replace")
        if name in _XML_BUILTIN:
            return m.group(0)
        val = html5.get(name + ";") or html5.get(name)
        return val.encode("utf-8") if val else m.group(0)
    return _ENT_RE.sub(repl, raw)

def parse_xml(raw: bytes):
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        return ET.fromstring(_fix_entities(raw))

BASE = "https://mbrozancowa.pl"
FEEDS = {"ogloszenia.json": BASE + "/category/ogloszenia-parafialne/feed/",
         "aktualnosci.json": BASE + "/category/aktualnosci/feed/"}
PAGE = BASE + "/nabozenstwa/"
INT_FEED = BASE + "/category/intencje-mszalne/feed/"
SB_URL = "https://njmwkktkctmfeyhqzbky.supabase.co"
LIMIT = 12
# Pomijamy wzmianki o zmarłych parafianach (imię, wiek, ulica). Usuń tę linię, jeśli parafia woli je pokazywać.
SKIP = re.compile(r"^(?:w\s+(?:tym|minionym|ubiegłym|zeszłym|ostatnim|mijającym)\s+tygodniu\s+)?(?:zmar[łl](?!ych)|odesz|pożegnal)", re.I)
NS = "{http://purl.org/rss/1.0/modules/content/}encoded"
TIME = re.compile(r"^\d{1,2}[.:,]\d{2}\b")

def get(url, mock):
    d = os.environ.get("MOCK_DIR")
    if d: return open(os.path.join(d, mock), "rb").read()
    h = {"User-Agent": "Mozilla/5.0 (compatible; LSO-MBR-Gdynia/1.0; +https://github.com/lso-mbr-gdynia/lso-mbr-gdynia.github.io)",
         "Accept": "application/rss+xml, application/xml, text/xml, text/html;q=0.9, */*;q=0.5", "Accept-Language": "pl,en;q=0.5"}
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30).read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"serwer odpowiedział {e.code} {e.reason} (nagłówek Server: {e.headers.get('Server')}); początek odpowiedzi: {e.read(160)!r}")

def clean(t): return re.sub(r"\s+", " ", t.replace("\xa0", " ")).strip()

class Blocks(HTMLParser):
    """Zbiera akapity (p) i punkty (li). Godziny zapisane indeksem górnym (8<sup>30</sup>) zamienia na 8.30."""
    def __init__(self):
        super().__init__(); self.out = []; self.cur = None; self.sup = False
    def handle_starttag(self, tag, attrs):
        if tag in ("p", "li"): self.cur = []; self.kind = tag
        elif tag == "br" and self.cur is not None: self.cur.append("\n")
        elif tag == "sup": self.sup = True
    def handle_endtag(self, tag):
        if tag == "sup": self.sup = False
        if tag in ("p", "li") and self.cur is not None:
            for x in "".join(self.cur).split("\n"):
                if clean(x): self.out.append((self.kind, clean(x)))
            self.cur = None
    def handle_data(self, d):
        if self.cur is None: return
        if self.sup and re.fullmatch(r"\s*\d{2}\s*", d) and re.search(r"(?<!\d)\d{1,2}$", "".join(self.cur)): d = "." + d.strip()
        self.cur.append(d)

NUM = re.compile(r"^(\d{1,2})\s*[.)]\s*(.+)$")
DATA = re.compile(r"^\d{1,2}\s*[.,]?\s*(?:n|nd|niedz|pn|pon|wt|śr|cz|pt|pi|sob)\b", re.I)  # „02. 01 SOB …” to data, nie numer punktu

PLAN = re.compile(r"^\d{1,2}[.\s]+(?:[IVX]+|\d{1,2})\s*\.?\s*(?:n|nd|niedz|pn|pon|wt|śr|cz\w*|pt|pią|sob)\b", re.I)  # „28 XII PN …”, „07. 01 CZT …”: nowy wiersz planu

def punkty(blocks):
    """Punkt ogłoszeń zaczyna się od kolejnego numeru. Godziny („16.00. W okresie…”), daty („02. 01 SOB…”)
    i wiersze bez numeru należą do punktu powyżej."""
    out, nr, num = [], 0, any(NUM.match(t) and NUM.match(t).group(1) == "1" for k, t in blocks)
    for kind, t in blocks:
        m = NUM.match(t)
        godz = re.match(r"^\d{1,2}[.:]\d{2}(?!\d)", t)
        if m and num and not godz and not DATA.match(m.group(2)) and nr < int(m.group(1)) <= nr + 2:
            nr = int(m.group(1)); out.append(m.group(2))
        elif not num or not out: out.append(re.sub(r"^\d{1,2}\s*[.)]\s+(?!\d)", "", t))
        else:
            ost = out[-1].split("\n")[-1]
            # długi wiersz urwany w pół zdania łączymy spacją, resztę zaczynamy od nowej linii
            out[-1] += (" " if len(ost) > 60 and not re.search(r"[.!?:;]$", ost) and not PLAN.match(t) else "\n") + t
    return [x for x in out if not SKIP.match(x)]

def feed(url, mock):
    posts = []
    for it in parse_xml(get(url, mock)).iter("item"):
        p = Blocks(); p.feed(it.findtext(NS) or "")
        posts.append({"title": clean(it.findtext("title") or ""), "date": parsedate_to_datetime(it.findtext("pubDate")).isoformat(),
                      "url": it.findtext("link") or "", "items": punkty(p.out)[:25]})
    posts = [p for p in posts if p["items"]][:LIMIT]
    if not posts: raise ValueError("brak wpisów w kanale")
    return posts

class Page(HTMLParser):
    """Zbiera nagłówki h3-h5 i akapity jako listę (tag, tekst); <br> zamienia na nową linię."""
    def __init__(self):
        super().__init__(); self.items = []; self.tag = None; self.buf = []
    def handle_starttag(self, tag, attrs):
        if tag in ("h3", "h4", "h5", "p", "li"): self.tag = tag; self.buf = []
        elif tag == "br" and self.tag: self.buf.append("\n")
    def handle_endtag(self, tag):
        if tag == self.tag: self.items.append((tag, "".join(self.buf))); self.tag = None
    def handle_data(self, d):
        if self.tag: self.buf.append(d)

def masses(url, mock):
    pg = Page(); pg.feed(get(url, mock).decode("utf-8", "replace"))
    title, secs, cur = "Porządek Mszy świętych", [], None
    for tag, raw in pg.items:
        if tag == "h3" and "Porządek" in raw: title = clean(raw)
        elif tag == "h4":
            cur = {"name": clean(raw), "lines": []}; secs.append(cur)
        elif cur is not None:
            for ln in raw.split("\n"):
                for part in re.split(r"\s+(?=\d{1,2}[.:]\d{2}\s*[–-])", clean(ln)):
                    if TIME.match(part): cur["lines"].append(part)
    secs = [s for s in secs if s["lines"]]
    if not secs: raise ValueError("nie znaleziono godzin Mszy")
    return {"title": title, "sections": secs}

def text_lines(html):
    html = re.sub(r"(?i)</t[dh]>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</(p|li|tr|h[1-6]|div)>", "\n", html)
    return [l for l in (clean(x) for x in unescape(re.sub(r"<[^>]+>", "", html)).split("\n")) if l]

def intentions():
    """Intencje mszalne trafiają do bazy (tylko dla zatwierdzonych członków), a nie do publicznego repozytorium."""
    rows = []
    for it in parse_xml(get(INT_FEED, "intencje.xml")).iter("item"):
        rows.append({"id": it.findtext("guid") or it.findtext("link"), "title": clean(it.findtext("title") or ""), "url": it.findtext("link") or "",
                     "posted_at": parsedate_to_datetime(it.findtext("pubDate")).isoformat(), "body": "\n".join(text_lines(it.findtext(NS) or ""))})
    rows = [r for r in rows if r["body"]][:8]
    if not rows: raise ValueError("brak intencji w kanale")
    if os.environ.get("DRY"): print(json.dumps(rows, ensure_ascii=False)[:700]); return
    key = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
    if not key: print("POMINIĘTO intencje: brak sekretu SUPABASE_SERVICE_KEY"); return
    h = {"apikey": key, "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates,return=minimal"}
    if key.startswith("eyJ"): h["Authorization"] = "Bearer " + key
    urllib.request.urlopen(urllib.request.Request(SB_URL + "/rest/v1/intentions?on_conflict=id", data=json.dumps(rows).encode(), headers=h, method="POST"), timeout=30)

def notify(title, body, url="./?tab=a", to=None):
    """Wysyła powiadomienie do członków (przez funkcję w Supabase). Bez sekretu PUSH_SECRET nic nie robi."""
    if os.environ.get("DRY"): print("POWIADOMIENIE:", title, "|", body, "| do:", to or "wszyscy"); return
    secret = os.environ.get("PUSH_SECRET", "").strip()
    if not secret: return
    h = {"Content-Type": "application/json", "x-push-secret": secret}
    urllib.request.urlopen(urllib.request.Request(SB_URL + "/functions/v1/send-push", data=json.dumps({"title": title, "body": body, "url": url, **({"to": to} if to else {})}).encode(), headers=h, method="POST"), timeout=30)

def koleda(h, teraz):
    """Przypomnienie o jutrzejszej (albo dzisiejszej) kolędzie: ministrantom i ks. Rafałowi, raz na dzień kolędy."""
    def g(p): return json.loads(urllib.request.urlopen(urllib.request.Request(SB_URL + "/rest/v1/" + p, headers=h), timeout=30).read() or b"[]")
    kto_z = {"rafal": "ks. Rafałem", "proboszcz": "ks. Proboszczem", "piotr": "ks. Piotrem"}
    try:
        dzis = teraz.date(); jutro = dzis + dt.timedelta(days=1)
        dni = g(f"koleda_days?select=*,koleda_tasks(*)&reminded=eq.false&day=gte.{dzis}&day=lte.{jutro}")
        if dni:
            ludzie = {p["id"]: p for p in g("profiles?select=id,name,rank&status=eq.approved")}
            ks = [p for p in ludzie.values() if p["rank"] == "ksiądz"]
            rafal = next((p for p in ks if "rafa" in p["name"].lower()), ks[0] if len(ks) == 1 else None)
        for d in dni:
            kiedy = "Dziś" if d["day"] == str(dzis) else "Jutro"
            gdzie = (d["area"] + ", " if d["area"] else "") + "zbiórka " + d["meet_at"] + (" " + d["place"][0].lower() + d["place"][1:] if d["place"] else "")
            ida = [t for t in d["koleda_tasks"] if t["status"] != "no"]
            for t in ida: notify(f"🏠 {kiedy} kolęda", f"Idziesz z {kto_z[t['priest']]}. {gdzie}.", "./?tab=a&inf=r", [t["user_id"]])
            z = [ludzie[t["user_id"]]["name"] for t in ida if t["priest"] == "rafal" and t["user_id"] in ludzie]
            if rafal and z: notify(f"🏠 {kiedy} kolęda", f"Z Księdzem: {', '.join(z)}. {gdzie}.", "./?tab=a&inf=r", [rafal["id"]])
            urllib.request.urlopen(urllib.request.Request(SB_URL + f"/rest/v1/koleda_days?id=eq.{d['id']}", data=b'{"reminded":true}',
                                   headers={**h, "Prefer": "return=minimal"}, method="PATCH"), timeout=30)
        print("kolęda, przypomnienia:", len(dni))
        for x in g(f"koleda_tasks?select=id,koleda_days!inner(day)&status=eq.no&sub_notified=is.null&koleda_days.day=gte.{dzis}"):
            urllib.request.urlopen(urllib.request.Request(SB_URL + "/functions/v1/send-push",
                data=json.dumps({"event": "koleda_sub", "task": x["id"]}).encode(), method="POST",
                headers={"Content-Type": "application/json", "x-push-secret": os.environ["PUSH_SECRET"].strip()}), timeout=30)
    except Exception as ex:
        print("UWAGA kolęda (uruchom supabase_nowa_wersja.sql, jeśli jeszcze nie):", str(ex)[:120])

def msze(h, teraz):
    """Zapisy na Msze: dzień wcześniej po 16:00 każdy zapisany dostaje jedno przypomnienie."""
    if teraz.hour < 16: return
    try:
        jutro = (teraz.date() + dt.timedelta(days=1)).isoformat()
        zs = json.loads(urllib.request.urlopen(urllib.request.Request(
            SB_URL + f"/rest/v1/msze_zapisy?select=id,hour,fn,user_id&day=eq.{jutro}&reminded=eq.false&order=hour.asc", headers=h), timeout=30).read() or b"[]")
        kto = {}
        for z in zs: kto.setdefault(z["user_id"], []).append(z)
        for uid, L in kto.items():
            notify("🕯️ Jutro służysz", ", ".join(z["hour"] + (" (" + z["fn"] + ")" if z["fn"] else "") for z in L) + ". Nie możesz? Wypisz się w aplikacji.", "./?tab=a&inf=m", [uid])
            ids = ",".join(str(z["id"]) for z in L)
            urllib.request.urlopen(urllib.request.Request(SB_URL + f"/rest/v1/msze_zapisy?id=in.({ids})", data=b'{"reminded":true}',
                                   headers={**h, "Prefer": "return=minimal"}, method="PATCH"), timeout=30)
        print("przypomnienia o Mszach:", len(kto))
    except Exception as ex:
        print("UWAGA zapisy na Msze:", str(ex)[:120])

def reminders():
    """Przypomnienie dzień przed wydarzeniem LSO (raz na wydarzenie), tylko między 8:00 a 21:00 czasu polskiego."""
    key = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
    if not key or not os.environ.get("PUSH_SECRET", "").strip():
        print("POMINIĘTO przypomnienia: brak sekretu SUPABASE_SERVICE_KEY lub PUSH_SECRET"); return
    try:
        from zoneinfo import ZoneInfo
        pl = ZoneInfo("Europe/Warsaw")
    except Exception:
        pl = dt.timezone(dt.timedelta(hours=1))
    now = dt.datetime.now(dt.timezone.utc)
    if not 8 <= now.astimezone(pl).hour < 21:
        print("przypomnienia: cisza nocna, sprawdzę przy następnym uruchomieniu"); return
    f = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    h = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"): h["Authorization"] = "Bearer " + key
    url = (SB_URL + "/rest/v1/events?select=*&reminded=eq.false"
           + "&starts_at=gt." + f(now) + "&starts_at=lte." + f(now + dt.timedelta(hours=26)))
    evs = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30).read() or b"[]")
    days = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
    for e in evs:
        t = dt.datetime.fromisoformat(e["starts_at"].replace("Z", "+00:00")).astimezone(pl)
        when = "Dziś" if t.date() == now.astimezone(pl).date() else "Jutro"
        kiedy = f"{days[t.weekday()]}, godz. {t:%H:%M}" + (f" · {e['place']}" if e.get("place") else "")
        komu = e.get("audience")  # None = wszyscy; lista = tylko zaproszeni
        if e.get("kind") == "zbiorka":
            # kto odpowiedział „nie mogę”, nie dostaje przypomnienia
            try:
                od = json.loads(urllib.request.urlopen(urllib.request.Request(
                    SB_URL + f"/rest/v1/event_answers?select=user_id&event_id=eq.{e['id']}&status=eq.no", headers=h), timeout=30).read() or b"[]")
                nie = {x["user_id"] for x in od}
                if nie:
                    if komu is None:
                        komu = [x["id"] for x in json.loads(urllib.request.urlopen(urllib.request.Request(
                            SB_URL + "/rest/v1/profiles?select=id&status=eq.approved", headers=h), timeout=30).read() or b"[]")]
                    komu = [u for u in komu if u not in nie]
            except Exception as ex:
                print("UWAGA odpowiedzi na zbiórkę:", str(ex)[:120])
        if komu is None or komu:
            notify(f"📅 {when}: {e['title']}", kiedy, "./?tab=a&inf=k", komu)
        if e.get("kind") in ("liturgia", "spotkanie"):
            # osobne przypomnienie dla każdego, kto ma funkcję albo coś przynosi
            try:
                ts = json.loads(urllib.request.urlopen(urllib.request.Request(
                    SB_URL + f"/rest/v1/event_tasks?select=user_id,label,status&event_id=eq.{e['id']}&user_id=not.is.null",
                    headers=h), timeout=30).read() or b"[]")
                kto = {}
                for x in ts:
                    if x.get("status") != "no": kto.setdefault(x["user_id"], []).append(x["label"])
                for uid, lab in kto.items():
                    co = ("Twoja funkcja: " if e["kind"] == "liturgia" else "Przynosisz: ") + ", ".join(lab)
                    notify(f"🕯️ {when}: {e['title']}", f"{co} · {kiedy}", "./?tab=a&inf=w", [uid])
            except Exception as ex:
                print("UWAGA przypomnienia funkcji:", str(ex)[:120])
        urllib.request.urlopen(urllib.request.Request(SB_URL + f"/rest/v1/events?id=eq.{e['id']}", data=b'{"reminded":true}',
                               headers={**h, "Prefer": "return=minimal"}, method="PATCH"), timeout=30)
    print("przypomnienia wysłane:", len(evs))
    koleda(h, now.astimezone(pl))
    msze(h, now.astimezone(pl))
    # prośby o zastępstwo zgłoszone w nocy (treść układa funkcja send-push, każda idzie tylko raz)
    try:
        ts = json.loads(urllib.request.urlopen(urllib.request.Request(
            SB_URL + "/rest/v1/event_tasks?select=id,events!inner(starts_at)&status=eq.no&sub_notified=is.null&events.starts_at=gt." + f(now),
            headers=h), timeout=30).read() or b"[]")
        for x in ts:
            urllib.request.urlopen(urllib.request.Request(SB_URL + "/functions/v1/send-push",
                data=json.dumps({"event": "substitute", "task": x["id"]}).encode(), method="POST",
                headers={"Content-Type": "application/json", "x-push-secret": os.environ["PUSH_SECRET"].strip()}), timeout=30)
        print("prośby o zastępstwo:", len(ts))
    except Exception as ex:
        print("UWAGA zastępstwa:", str(ex)[:120])

def save(name, data):
    open(name, "w", encoding="utf-8").write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")

# ── CZYTANIA: paulus.org.pl, wklejane do zamkniętej bazy (readings), nigdy nie nadpisują wpisu admina ──
READ_BASE = "https://www.paulus.org.pl/czytania?data="
READ_DAYS_AHEAD = 9  # dziś + 8 dni: w niedzielę są już czytania na następną niedzielę
READ_HEADERS = ["PIERWSZE CZYTANIE", "DRUGIE CZYTANIE", "PSALM RESPONSORYJNY", "ŚPIEW PRZED EWANGELIĄ", "EWANGELIA"]
READ_DIV = re.compile(r'<div[^>]*style="[^"]*text-align:\s*justify[^"]*"[^>]*>(.*?)</div>', re.S | re.I)

def _read_ref(line):
    m = re.search(r"\(([^)]*)\)\s*$", line)
    return m.group(1).strip() if m else ""

def _read_core(line):
    return re.sub(r"\s*\([^)]*\)\s*$", "", line).strip().upper()

def reading_for(day):
    """day: datetime.date. Zwraca słownik sekcja -> {ref, text} albo rzuca wyjątek, jeśli strony nie da się rozpoznać."""
    url = READ_BASE + f"{day.year}-{day.month}-{day.day}"
    html = get(url, f"czytania-{day.isoformat()}.htm").decode("utf-8", "replace")
    m = READ_DIV.search(html)
    if not m: raise ValueError("nie znaleziono bloku czytań na stronie (zmieniła się struktura?)")
    body = re.sub(r"(?i)<br\s*/?>", "\n", m.group(1))
    body = re.sub(r"<[^>]+>", "", body)
    lines = [clean(unescape(x)) for x in body.split("\n")]
    lines = [x for x in lines if x]
    sections, cur = {}, None
    for ln in lines:
        core = _read_core(ln)
        if core in READ_HEADERS:
            cur = core; sections[cur] = {"ref": _read_ref(ln), "text": []}
        elif cur:
            sections[cur]["text"].append(ln)
    for v in sections.values(): v["text"] = "\n".join(v["text"])
    if "EWANGELIA" not in sections or "PIERWSZE CZYTANIE" not in sections:
        raise ValueError("brak kluczowych sekcji (czytanie/Ewangelia) w odpowiedzi strony")
    return sections

def format_reading(sections):
    parts = []
    for key in READ_HEADERS:
        if key not in sections: continue
        s = sections[key]
        head = key + (f" ({s['ref']})" if s["ref"] else "")
        parts.append(head + "\n" + s["text"])
    return "\n\n".join(parts)[:19000]

def czytania():
    """Pobiera czytania na dziś i kilka kolejnych dni; wstawia do bazy tylko tam, gdzie admin jeszcze nic nie wpisał
    (ignore-duplicates - ręczny wpis w aplikacji zawsze wygrywa i nigdy nie jest nadpisywany)."""
    key = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
    if not key: print("POMINIĘTO czytania: brak sekretu SUPABASE_SERVICE_KEY"); return
    h = {"apikey": key, "Content-Type": "application/json", "Prefer": "resolution=ignore-duplicates,return=minimal"}
    if key.startswith("eyJ"): h["Authorization"] = "Bearer " + key
    today, errs, ok_n = dt.date.today(), [], 0
    have = set()
    try:  # dni, które już są w bazie (z poprzednich uruchomień albo wpisane przez admina), pomijamy: mniej zapytań do paulus.org.pl
        r = urllib.request.urlopen(urllib.request.Request(SB_URL + "/rest/v1/readings?select=day&day=gte." + today.isoformat(),
            headers={k: v for k, v in h.items() if k != "Prefer"}), timeout=30)
        have = {x["day"] for x in json.loads(r.read().decode() or "[]")}
    except Exception as e:
        print("UWAGA czytania: nie udało się sprawdzić istniejących dni -", str(e)[:120])
    for i in range(READ_DAYS_AHEAD):
        d = today + dt.timedelta(days=i)
        if d.isoformat() in have:
            ok_n += 1; continue
        try:
            body = format_reading(reading_for(d))
            urllib.request.urlopen(urllib.request.Request(SB_URL + "/rest/v1/readings?on_conflict=day",
                data=json.dumps([{"day": d.isoformat(), "body": body}]).encode(), headers=h, method="POST"), timeout=30)
            ok_n += 1
        except Exception as e:
            errs.append(f"{d.isoformat()}: {str(e)[:120]}")
    if not ok_n: raise RuntimeError("; ".join(errs) or "nie udało się pobrać żadnego dnia")
    if errs: print("UWAGA czytania - część dni nie pobrana:", "; ".join(errs))

def main():
    ok, fail = 0, 0
    jobs = [(n, lambda u=u, n=n: feed(u, n.replace(".json", ".xml")), True) for n, u in FEEDS.items()]
    jobs.append(("nabozenstwa.json", lambda: masses(PAGE, "nabozenstwa.html"), True))
    jobs.append(("intencje (baza)", intentions, False))
    jobs.append(("czytania (baza)", czytania, False))
    jobs.append(("przypomnienia o wydarzeniach", reminders, False))
    for name, f, to_file in jobs:
        try:
            d = f()
            if to_file:
                prev = None
                if name == "ogloszenia.json" and os.path.exists(name):
                    try: prev = json.load(open(name, encoding="utf-8"))
                    except Exception: prev = None
                save(name, d)
                if prev and d and d[0]["url"] != prev[0]["url"]:
                    try: notify("Nowe ogłoszenia parafialne", d[0]["title"])
                    except Exception as e: print("BŁĄD powiadomienia -", e)
            ok += 1; print("OK", name)
        except Exception as e:
            fail += 1; msg = str(e).replace("\n", " ")[:300]
            print("BŁĄD", name, "-", msg); print(f"::error title=Nie udało się pobrać: {name}::{msg}")
    if not ok or fail: sys.exit(1)

if __name__ == "__main__": main()
