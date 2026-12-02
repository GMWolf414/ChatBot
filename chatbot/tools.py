"""Narzędzia deterministyczne: terminy, PCC-3, lista dokumentów, plik kalendarza (.ics).

Liczby pochodzą z zatwierdzonych faktów: W4 (30/90 dni), W7 (PCC 2%, powyżej 1000 zł, 14 dni), W3 (opłaty), W6 (17 zł).
Gdy fakty zostaną zmienione w panelu, strona „Terminy i dokumenty” pokaże ostrzeżenie (patrz Storage.stale_tools),
dopóki administrator nie zatwierdzi narzędzi.
"""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from .nlp import fmt_pln
from .storage import TOOL_FACTS, TZ  # noqa: F401

REG_DAYS = 30          # W4
REG_DAYS_BUSINESS = 90  # W4 – przedsiębiorcy prowadzący obrót pojazdami
DEREG_DAYS = 30        # zawiadomienie o zbyciu pojazdu (wyrejestrowanie) – osoba fizyczna; źródło: serwisy urzędowe, NIE ma tego w bazie W1–W7
DEREG_DAYS_BUSINESS = 90  # j.w. – przedsiębiorca (do potwierdzenia w wydziale komunikacji)
PCC_DAYS = 14          # W7
PCC_RATE = 0.02        # W7
PCC_THRESHOLD = 1000   # W7 – „powyżej 1000 zł”


def today() -> date:
    return datetime.now(TZ).date()


def fmt_date(d: date) -> str:
    return d.strftime("%d.%m.%Y")


@dataclass
class Deadline:
    name: str
    start: date
    last_day: date
    days_total: int

    @property
    def left(self) -> int:
        return (self.last_day - today()).days

    @property
    def status(self) -> str:
        if self.left < 0:
            return "termin minął"
        if self.left <= 3:
            return "pilne"
        return "w terminie"

    def sentence(self) -> str:
        if self.left < 0:
            return f"Termin minął {-self.left} dni temu (ostatni dzień: {fmt_date(self.last_day)})."
        if self.left == 0:
            return f"Dziś jest ostatni dzień terminu ({fmt_date(self.last_day)})."
        return f"Ostatni dzień terminu: {fmt_date(self.last_day)} (zostało {self.left} dni)."


def registration_deadline(purchase: date, business: bool = False) -> Deadline:
    n = REG_DAYS_BUSINESS if business else REG_DAYS
    return Deadline("Wniosek o rejestrację pojazdu", purchase, purchase + timedelta(days=n), n)


def deregistration_deadline(sale: date, business: bool = False) -> Deadline:
    """Termin zawiadomienia starosty o zbyciu pojazdu (skutkuje wyrejestrowaniem) – liczony od dnia sprzedaży / zbycia."""
    n = DEREG_DAYS_BUSINESS if business else DEREG_DAYS
    return Deadline("Zawiadomienie o zbyciu pojazdu (wyrejestrowanie)", sale, sale + timedelta(days=n), n)


def pcc_deadline(contract: date) -> Deadline:
    return Deadline("Deklaracja PCC-3", contract, contract + timedelta(days=PCC_DAYS), PCC_DAYS)


def pcc_tax(value: float) -> dict:
    """PCC od zakupu auta od osoby prywatnej: 2% wartości rynkowej, gdy wartość przekracza 1000 zł (W7)."""
    applies = value > PCC_THRESHOLD
    tax = round(value * PCC_RATE, 2) if applies else 0.0
    return {"applies": applies, "tax": tax, "value": value}


def pcc_sentence(value: float) -> str:
    r = pcc_tax(value)
    if not r["applies"]:
        return f" Przy wartości {fmt_pln(value)} (nie więcej niż 1000 zł) PCC nie obowiązuje."
    return f" Przy wartości {fmt_pln(value)} podatek wynosi **{fmt_pln(r['tax'])}**."


# ------------------------------------------------------------------------------ oceny terminów w czacie
def elapsed_days(purchase_date: date | None, days_elapsed: int | None) -> int | None:
    if days_elapsed is not None:
        return days_elapsed
    if purchase_date is not None:
        return (today() - purchase_date).days
    return None


def deadline_assessment(purchase_date: date | None, days_elapsed: int | None, business: bool = False) -> str:
    """Zdanie podsumowujące termin rejestracji dla znanej daty lub liczby dni od zakupu."""
    n = elapsed_days(purchase_date, days_elapsed)
    if n is None:
        return ""
    total = REG_DAYS_BUSINESS if business else REG_DAYS
    left = total - n
    if purchase_date is not None and days_elapsed is None:
        last = purchase_date + timedelta(days=total)
        if left < 0:
            return f"\n\nZakup: {fmt_date(purchase_date)} — ostatni dzień na wniosek o rejestrację: {fmt_date(last)}. Termin minął {-left} dni temu."
        return f"\n\nZakup: {fmt_date(purchase_date)} — ostatni dzień na wniosek o rejestrację: **{fmt_date(last)}** (zostało {left} dni)."
    if left < 0:
        return f"\n\nOd zakupu minęło {n} dni, więc termin {total} dni został przekroczony o {-left} dni."
    return f"\n\nOd zakupu minęło {n} dni, więc do końca terminu {total} dni zostało {left} dni."


def stress_assessment(purchase_date: date | None, days_elapsed: int | None) -> tuple[str, str]:
    """(ocena_stres, pcc_stres) dla szablonu deadline.stress."""
    n = elapsed_days(purchase_date, days_elapsed)
    if n is None:
        return ("Termin na złożenie wniosku o rejestrację wynosi **30 dni** od daty zakupu (90 dni dla przedsiębiorców prowadzących obrót pojazdami) "
                "— sprawdź, ile dni minęło od zakupu.", "")
    left = REG_DAYS - n
    if left > 0:
        main = f"Od zakupu minęło {n} dni, więc do końca 30-dniowego terminu na rejestrację zostało **{left} dni**."
    elif left == 0:
        main = f"Od zakupu minęło {n} dni — dziś jest ostatni dzień 30-dniowego terminu na rejestrację."
    else:
        main = f"Od zakupu minęło {n} dni, więc 30-dniowy termin na rejestrację został przekroczony o {-left} dni."
    pleft = PCC_DAYS - n
    if pleft >= 0:
        pcc = f" (przy {n} dniach od zakupu zostało {pleft} dni)"
    else:
        pcc = f" (przy {n} dniach od zakupu ten termin został już przekroczony — skontaktuj się z urzędem skarbowym)"
    return main, pcc


# ------------------------------------------------------------------------------ lista dokumentów (kreator)
def bullets(text: str) -> list[str]:
    """Wyciąga punkty „- …” z tekstu szablonu (jedno źródło prawdy: szablony czatu)."""
    return [m.group(1).strip().rstrip(",;.") for m in re.finditer(r"^- (.+)$", text, flags=re.M)]


# ------------------------------------------------------------------------------ pobieranie wypełnionej listy
Checklist = list[tuple[str, list[tuple[str, bool]]]]   # [(nagłówek grupy, [(punkt, odhaczony)])]


def checklist_stats(groups: Checklist) -> tuple[int, int]:
    items = [done for _, entries in groups for _, done in entries]
    return sum(items), len(items)


def checklist_txt(title: str, groups: Checklist, notes: str = "", footer: str = "", when: date | None = None) -> str:
    done, total = checklist_stats(groups)
    lines = [title, "=" * len(title), f"Data: {fmt_date(when or today())} · wykonano {done} z {total}", ""]
    for head, entries in groups:
        lines.append(head)
        lines += [f"[{'x' if d else ' '}] {text}" for text, d in entries]
        lines.append("")
    if notes.strip():
        lines += ["Notatki:", notes.strip(), ""]
    if footer:
        lines.append(footer)
    return "\n".join(lines) + "\n"


def checklist_html(title: str, groups: Checklist, notes: str = "", footer: str = "", when: date | None = None) -> str:
    """Samodzielny plik HTML do wydruku lub zapisu jako PDF z przeglądarki (Ctrl+P). Cała treść jest escapowana."""
    e = html.escape
    done, total = checklist_stats(groups)
    body = [f"<h1>{e(title)}</h1>", f"<p class='meta'>Data: {fmt_date(when or today())} · wykonano {done} z {total}</p>"]
    for head, entries in groups:
        body.append(f"<h2>{e(head)}</h2><ul>")
        for text, d in entries:
            body.append(f"<li class='{'done' if d else ''}'><span class='box'>{'&#10003;' if d else ''}</span>{e(text)}</li>")
        body.append("</ul>")
    if notes.strip():
        body.append(f"<h2>Notatki</h2><p class='notes'>{e(notes.strip())}</p>")
    if footer:
        body.append(f"<p class='foot'>{e(footer)}</p>")
    css = ("body{font-family:system-ui,Arial,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:#111}"
           "h1{font-size:1.5rem}h2{font-size:1.1rem;margin-top:1.4rem}.meta,.foot{color:#444;font-size:.9rem}ul{list-style:none;padding:0}"
           "li{display:flex;gap:.6rem;align-items:flex-start;margin:.35rem 0}.box{flex:none;width:1.1rem;height:1.1rem;border:2px solid #111;"
           "text-align:center;line-height:1.1rem;font-weight:700}li.done{color:#555}.notes{white-space:pre-wrap}")
    return ("<!doctype html><html lang='pl'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{e(title)}</title><style>{css}</style></head><body>" + "".join(body) + "</body></html>")


# ------------------------------------------------------------------------------ plik kalendarza (.ics)
def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= 74:
        return line
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 74:
            out.append(cur)
            cur = " " + ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n".join(out)


def build_ics(events: list[tuple[str, date, str]], remind_days_before: int = 3) -> str:
    """Plik .ics z całodziennymi wydarzeniami i przypomnieniem – zamiast zbierania danych kontaktowych."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AC Pajace//Asystent rejestracji samochodu//PL",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Terminy rejestracji pojazdu"]
    for title, day, desc in events:
        uid = hashlib.sha1(f"{title}{day}".encode()).hexdigest()[:20] + "@ac-pajace"
        lines += [
            "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}",
            f"SUMMARY:{_esc(title)}", f"DESCRIPTION:{_esc(desc)}",
            "BEGIN:VALARM", f"TRIGGER:-P{remind_days_before}D", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(title)}", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"
