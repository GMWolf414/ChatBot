"""Warstwa danych (SQLite): baza wiedzy, szablony, prompty, ustawienia, zapisy rozmów, statystyki.

Zasady zgodne z ADR-003 i wymaganiami pozafunkcjonalnymi:
 * zapisy rozmów są usuwane po `retention_days` (domyślnie 30 dni),
 * agregaty (liczniki intencji/tras) nie zawierają treści wiadomości i przeżywają retencję,
 * hasła i klucze API nie są nigdzie zapisywane.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from .config import DB_PATH, DEFAULT_SETTINGS, SEED_DIR, TIMEZONE

TZ = ZoneInfo(TIMEZONE)
TOOL_FACTS = ["W1", "W3", "W4", "W5", "W6", "W7"]  # fakty, z których korzystają narzędzia (kreator, kalkulatory)

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, short TEXT DEFAULT '', link TEXT DEFAULT '',
  owner TEXT DEFAULT '', rights TEXT DEFAULT 'urzędowy', personal_data TEXT DEFAULT 'nie',
  valid_to TEXT DEFAULT '', responsible TEXT DEFAULT '', notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS facts(
  id TEXT PRIMARY KEY, topic TEXT NOT NULL, content TEXT NOT NULL, source_id INTEGER, valid_to TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'approved', stories TEXT DEFAULT '', updated_at REAL, updated_by TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS fact_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, fact_id TEXT, topic TEXT, content TEXT, source_id INTEGER, valid_to TEXT,
  status TEXT, stories TEXT, changed_at REAL, changed_by TEXT);
CREATE TABLE IF NOT EXISTS embeddings(
  fact_id TEXT, model TEXT, text_hash TEXT, dim INTEGER, vec BLOB, PRIMARY KEY(fact_id, model));
CREATE TABLE IF NOT EXISTS templates(
  key TEXT PRIMARY KEY, title TEXT, text_a TEXT NOT NULL, text_b TEXT DEFAULT '', facts TEXT DEFAULT '[]',
  fact_hashes TEXT DEFAULT '{}', enabled INTEGER DEFAULT 1, updated_at REAL);
CREATE TABLE IF NOT EXISTS prompts(
  version TEXT PRIMARY KEY, hypothesis TEXT, text TEXT, temperature REAL, max_tokens INTEGER,
  persona TEXT DEFAULT '{}', updated_at REAL);
CREATE TABLE IF NOT EXISTS test_cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, q TEXT NOT NULL, kind INTEGER DEFAULT 0, expected TEXT DEFAULT '',
  answer TEXT DEFAULT '', source TEXT DEFAULT '', must_contain TEXT DEFAULT '[]', must_contain_any TEXT DEFAULT '[]',
  must_not TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS conversations(
  id TEXT PRIMARY KEY, started_at REAL, ended_at REAL, end_reason TEXT DEFAULT '', prompt_version TEXT,
  origin TEXT DEFAULT '', n_messages INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT, ts REAL, role TEXT, text TEXT, route TEXT DEFAULT '',
  intent TEXT DEFAULT '', confidence REAL, facts TEXT DEFAULT '[]', flags TEXT DEFAULT '[]', t_first_ms INTEGER,
  t_total_ms INTEGER, model TEXT DEFAULT '', prompt_version TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER, conv_id TEXT, ts REAL, rating INTEGER, comment TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS stats_daily(day TEXT, kind TEXT, key TEXT, n INTEGER, PRIMARY KEY(day, kind, key));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS auth_attempts(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, ok INTEGER);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id);
CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts);
CREATE INDEX IF NOT EXISTS idx_conv_started ON conversations(started_at);
CREATE INDEX IF NOT EXISTS idx_feedback_msg ON feedback(message_id);
"""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def today_str(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), TZ).strftime("%Y-%m-%d")


class Storage:
    def __init__(self, path: Path | str = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        with self._write_lock:
            self._conn().executescript(SCHEMA)  # executescript sam zatwierdza – poza tx()
        self.seed_if_empty()

    # ------------------------------------------------------------------ połączenia
    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    @contextmanager
    def tx(self):
        with self._write_lock:
            c = self._conn()
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise

    def q(self, sql: str, args: Iterable = ()) -> list[sqlite3.Row]:
        return self._conn().execute(sql, tuple(args)).fetchall()

    def q1(self, sql: str, args: Iterable = ()) -> sqlite3.Row | None:
        return self._conn().execute(sql, tuple(args)).fetchone()

    def ex(self, sql: str, args: Iterable = ()) -> int:
        with self.tx() as c:
            return c.execute(sql, tuple(args)).lastrowid

    # ------------------------------------------------------------------ dane startowe
    def seed_if_empty(self) -> None:
        if not self.q1("SELECT 1 FROM facts LIMIT 1") and (SEED_DIR / "knowledge_base.json").exists():
            self.import_kb(json.loads((SEED_DIR / "knowledge_base.json").read_text(encoding="utf-8")), actor="seed", replace=True)
        if not self.q1("SELECT 1 FROM prompts LIMIT 1"):
            self.reset_prompts()
        if not self.q1("SELECT 1 FROM test_cases LIMIT 1"):
            self.reset_test_cases()
        if not self.q1("SELECT 1 FROM templates LIMIT 1"):
            self.reset_templates()
        if self.get_meta("tools_baseline") is None:
            self.approve_tools()

    def reset_prompts(self) -> None:
        data = json.loads((SEED_DIR / "prompts.json").read_text(encoding="utf-8"))
        with self.tx() as c:
            for ver, p in data.items():
                c.execute(
                    "INSERT OR REPLACE INTO prompts(version,hypothesis,text,temperature,max_tokens,persona,updated_at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (ver, p["hypothesis"], p["text"], p["temperature"], p["max_tokens"],
                     json.dumps(p["persona"], ensure_ascii=False), time.time()))

    def reset_test_cases(self) -> None:
        data = json.loads((SEED_DIR / "test_questions.json").read_text(encoding="utf-8"))
        with self.tx() as c:
            c.execute("DELETE FROM test_cases")
            for t in data["cases"]:
                c.execute(
                    "INSERT INTO test_cases(q,kind,expected,answer,source,must_contain,must_contain_any,must_not)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (t["q"], t["kind"], t["expected"], t["answer"], t["source"],
                     json.dumps(t["must_contain"], ensure_ascii=False),
                     json.dumps(t["must_contain_any"], ensure_ascii=False),
                     json.dumps(t["must_not"], ensure_ascii=False)))

    def reset_templates(self) -> None:
        from .seed_templates import TEMPLATES  # import lokalny – unika cyklu

        with self.tx() as c:
            c.execute("DELETE FROM templates")
        for key, t in TEMPLATES.items():
            self.save_template(key, t["title"], t["a"], t.get("b", ""), t.get("facts", []), enabled=True)

    # ------------------------------------------------------------------ ustawienia
    def get_settings(self) -> dict[str, Any]:
        values = dict(DEFAULT_SETTINGS)
        for r in self.q("SELECT key,value FROM settings"):
            if r["key"] in values:
                try:
                    values[r["key"]] = json.loads(r["value"])
                except Exception:
                    pass
        return values

    def set_setting(self, key: str, value: Any) -> None:
        self.ex("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def reset_setting(self, key: str) -> None:
        self.ex("DELETE FROM settings WHERE key=?", (key,))

    # ------------------------------------------------------------------ źródła i fakty
    def list_sources(self) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM sources ORDER BY id")]

    def get_source(self, source_id: int | None) -> dict | None:
        if source_id is None:
            return None
        r = self.q1("SELECT * FROM sources WHERE id=?", (source_id,))
        return dict(r) if r else None

    def save_source(self, data: dict, actor: str = "admin") -> int:
        cols = ["title", "short", "link", "owner", "rights", "personal_data", "valid_to", "responsible", "notes"]
        vals = [data.get(c, "") or "" for c in cols]
        if data.get("id"):
            self.ex(f"UPDATE sources SET {','.join(c + '=?' for c in cols)} WHERE id=?", (*vals, data["id"]))
            sid = int(data["id"])
        else:
            sid = self.ex(f"INSERT INTO sources({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)
        self.audit("source.save", f"{actor}: źródło #{sid} „{data.get('title', '')[:60]}”")
        return sid

    def delete_source(self, source_id: int) -> bool:
        if self.q1("SELECT 1 FROM facts WHERE source_id=? AND status!='archived'", (source_id,)):
            return False
        self.ex("DELETE FROM sources WHERE id=?", (source_id,))
        self.audit("source.delete", f"źródło #{source_id}")
        return True

    def list_facts(self, include_archived: bool = False) -> list[dict]:
        sql = "SELECT * FROM facts" + ("" if include_archived else " WHERE status!='archived'")
        rows = [dict(r) for r in self.q(sql)]
        rows.sort(key=lambda r: (len(r["id"]), r["id"]))
        return rows

    def get_fact(self, fact_id: str) -> dict | None:
        r = self.q1("SELECT * FROM facts WHERE id=?", (fact_id,))
        return dict(r) if r else None

    def next_fact_id(self) -> str:
        nums = [int(r["id"][1:]) for r in self.q("SELECT id FROM facts") if r["id"][1:].isdigit()]
        return f"W{(max(nums) if nums else 0) + 1}"

    def save_fact(self, fact: dict, actor: str = "admin") -> dict:
        """Zapisuje fakt z walidacją (US_028): bez źródła lub daty ważności fakt trafia do weryfikacji."""
        f = dict(fact)
        f["id"] = f.get("id") or self.next_fact_id()
        f["topic"] = (f.get("topic") or "").strip()
        f["content"] = (f.get("content") or "").strip()
        warnings = []
        if not f["topic"] or not f["content"]:
            raise ValueError("Temat i treść faktu są wymagane.")
        if f.get("status") == "approved" and (not f.get("source_id") or not f.get("valid_to")):
            f["status"] = "review"
            warnings.append("Brak źródła lub daty ważności – fakt oznaczono jako „do weryfikacji” i nie zostanie użyty w odpowiedziach.")
        now = time.time()
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO facts(id,topic,content,source_id,valid_to,status,stories,updated_at,updated_by)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (f["id"], f["topic"], f["content"], f.get("source_id"), f.get("valid_to") or "",
                 f.get("status") or "review", f.get("stories") or "", now, actor))
            c.execute(
                "INSERT INTO fact_versions(fact_id,topic,content,source_id,valid_to,status,stories,changed_at,changed_by)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (f["id"], f["topic"], f["content"], f.get("source_id"), f.get("valid_to") or "",
                 f.get("status") or "review", f.get("stories") or "", now, actor))
        self.audit("fact.save", f"{actor}: fakt {f['id']} ({f['status']})")
        f["warnings"] = warnings
        return f

    def archive_fact(self, fact_id: str, actor: str = "admin") -> None:
        f = self.get_fact(fact_id)
        if f:
            f["status"] = "archived"
            self.save_fact(f, actor)

    def fact_history(self, fact_id: str) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM fact_versions WHERE fact_id=? ORDER BY id DESC", (fact_id,))]

    def import_kb(self, data: dict, actor: str = "admin", replace: bool = False) -> int:
        if replace:
            with self.tx() as c:
                c.execute("DELETE FROM facts")
                c.execute("DELETE FROM sources")
                c.execute("DELETE FROM embeddings")
        for s in data.get("sources", []):
            with self.tx() as c:
                c.execute(
                    "INSERT OR REPLACE INTO sources(id,title,short,link,owner,rights,personal_data,valid_to,responsible,notes)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (s["id"], s["title"], s.get("short", ""), s.get("link", ""), s.get("owner", ""), s.get("rights", ""),
                     s.get("personal_data", "nie"), s.get("valid_to", ""), s.get("responsible", ""), s.get("notes", "")))
        n = 0
        for f in data.get("facts", []):
            self.save_fact(f, actor)
            n += 1
        return n

    def export_kb(self) -> dict:
        return {"sources": self.list_sources(),
                "facts": [{k: f[k] for k in ("id", "topic", "content", "source_id", "valid_to", "status", "stories")}
                          for f in self.list_facts(include_archived=False)]}

    # ------------------------------------------------------------------ embeddingi (lokalna baza wektorowa)
    def get_embeddings(self, model: str) -> dict[str, tuple[str, bytes]]:
        return {r["fact_id"]: (r["text_hash"], r["vec"]) for r in self.q("SELECT * FROM embeddings WHERE model=?", (model,))}

    def put_embedding(self, fact_id: str, model: str, h: str, vec_bytes: bytes, dim: int) -> None:
        self.ex("INSERT OR REPLACE INTO embeddings(fact_id,model,text_hash,dim,vec) VALUES(?,?,?,?,?)",
                (fact_id, model, h, dim, vec_bytes))

    def clear_embeddings(self) -> None:
        self.ex("DELETE FROM embeddings")

    # ------------------------------------------------------------------ szablony
    def list_templates(self) -> list[dict]:
        out = []
        for r in self.q("SELECT * FROM templates ORDER BY key"):
            d = dict(r)
            d["facts"] = json.loads(d["facts"] or "[]")
            d["fact_hashes"] = json.loads(d["fact_hashes"] or "{}")
            out.append(d)
        return out

    def get_template(self, key: str) -> dict | None:
        r = self.q1("SELECT * FROM templates WHERE key=?", (key,))
        if not r:
            return None
        d = dict(r)
        d["facts"] = json.loads(d["facts"] or "[]")
        d["fact_hashes"] = json.loads(d["fact_hashes"] or "{}")
        return d

    def save_template(self, key: str, title: str, text_a: str, text_b: str, facts: list[str], enabled: bool = True) -> None:
        """Zapis szablonu = zatwierdzenie: zapamiętuje skróty treści powiązanych faktów (wykrywanie nieaktualności)."""
        hashes = {}
        for fid in facts:
            f = self.get_fact(fid)
            if f:
                hashes[fid] = text_hash(f["content"])
        self.ex(
            "INSERT OR REPLACE INTO templates(key,title,text_a,text_b,facts,fact_hashes,enabled,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (key, title, text_a, text_b or "", json.dumps(facts), json.dumps(hashes), 1 if enabled else 0, time.time()))

    def stale_templates(self) -> list[dict]:
        """Szablony, których powiązane fakty zmieniły się od ostatniego zatwierdzenia szablonu."""
        out = []
        facts = {f["id"]: f for f in self.list_facts(include_archived=True)}
        for t in self.list_templates():
            reasons = []
            for fid in t["facts"]:
                f = facts.get(fid)
                if f is None or f["status"] == "archived":
                    reasons.append(f"{fid}: fakt usunięty")
                elif t["fact_hashes"].get(fid) != text_hash(f["content"]):
                    reasons.append(f"{fid}: treść faktu zmieniona")
            if reasons:
                t["stale_reasons"] = reasons
                out.append(t)
        return out

    # ------------------------------------------------------------------ metadane i aktualność narzędzi
    def get_meta(self, key: str, default: Any = None) -> Any:
        r = self.q1("SELECT value FROM settings WHERE key=?", ("meta:" + key,))
        return json.loads(r["value"]) if r else default

    def set_meta(self, key: str, value: Any) -> None:
        self.ex("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("meta:" + key, json.dumps(value, ensure_ascii=False)))

    def approve_tools(self) -> None:
        """Zatwierdza narzędzia (kreator, kalkulatory) względem aktualnej treści faktów TOOL_FACTS."""
        base = {}
        for fid in TOOL_FACTS:
            f = self.get_fact(fid)
            if f:
                base[fid] = text_hash(f["content"])
        self.set_meta("tools_baseline", base)

    def stale_tools(self) -> list[str]:
        base = self.get_meta("tools_baseline", {}) or {}
        out = []
        for fid in TOOL_FACTS:
            f = self.get_fact(fid)
            if f is None or f["status"] == "archived":
                out.append(f"{fid}: fakt usunięty")
            elif base.get(fid) != text_hash(f["content"]):
                out.append(f"{fid}: treść faktu zmieniona")
        return out

    # ------------------------------------------------------------------ prompty
    def get_prompt(self, version: str) -> dict:
        r = self.q1("SELECT * FROM prompts WHERE version=?", (version,))
        if r is None:
            r = self.q1("SELECT * FROM prompts ORDER BY version LIMIT 1")
        d = dict(r)
        d["persona"] = json.loads(d.get("persona") or "{}")
        return d

    def save_prompt(self, version: str, text: str, temperature: float, max_tokens: int, hypothesis: str | None = None) -> None:
        cur = self.get_prompt(version)
        self.ex("UPDATE prompts SET text=?, temperature=?, max_tokens=?, hypothesis=?, updated_at=? WHERE version=?",
                (text, temperature, max_tokens, hypothesis if hypothesis is not None else cur["hypothesis"], time.time(), version))
        self.audit("prompt.save", f"prompt {version}")

    # ------------------------------------------------------------------ przypadki testowe
    def list_test_cases(self) -> list[dict]:
        out = []
        for r in self.q("SELECT * FROM test_cases ORDER BY id"):
            d = dict(r)
            for k in ("must_contain", "must_contain_any", "must_not"):
                d[k] = json.loads(d[k] or "[]")
            out.append(d)
        return out

    def save_test_case(self, d: dict) -> int:
        vals = (d["q"], d.get("kind", 0), d.get("expected", ""), d.get("answer", ""), d.get("source", ""),
                json.dumps(d.get("must_contain", []), ensure_ascii=False),
                json.dumps(d.get("must_contain_any", []), ensure_ascii=False),
                json.dumps(d.get("must_not", []), ensure_ascii=False))
        if d.get("id"):
            self.ex("UPDATE test_cases SET q=?,kind=?,expected=?,answer=?,source=?,must_contain=?,must_contain_any=?,must_not=? WHERE id=?",
                    (*vals, d["id"]))
            return d["id"]
        return self.ex("INSERT INTO test_cases(q,kind,expected,answer,source,must_contain,must_contain_any,must_not) VALUES(?,?,?,?,?,?,?,?)", vals)

    def delete_test_case(self, case_id: int) -> None:
        self.ex("DELETE FROM test_cases WHERE id=?", (case_id,))

    # ------------------------------------------------------------------ rozmowy i wiadomości
    def start_conversation(self, conv_id: str, prompt_version: str) -> None:
        self.ex("INSERT OR IGNORE INTO conversations(id,started_at,prompt_version) VALUES(?,?,?)",
                (conv_id, time.time(), prompt_version))
        self.bump("event", "conversation_started")

    def end_conversation(self, conv_id: str, reason: str) -> None:
        self.ex("UPDATE conversations SET ended_at=?, end_reason=? WHERE id=? AND ended_at IS NULL",
                (time.time(), reason, conv_id))

    def set_conversation_origin(self, conv_id: str, origin: str) -> None:
        self.ex("UPDATE conversations SET origin=? WHERE id=?", (origin or "", conv_id))

    def log_message(self, conv_id: str, role: str, text: str, **meta) -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO messages(conv_id,ts,role,text,route,intent,confidence,facts,flags,t_first_ms,t_total_ms,model,prompt_version)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (conv_id, time.time(), role, text, meta.get("route", ""), meta.get("intent", ""), meta.get("confidence"),
                 json.dumps(meta.get("facts", []), ensure_ascii=False), json.dumps(meta.get("flags", []), ensure_ascii=False),
                 meta.get("t_first_ms"), meta.get("t_total_ms"), meta.get("model", ""), meta.get("prompt_version", "")))
            c.execute("UPDATE conversations SET n_messages=n_messages+1 WHERE id=?", (conv_id,))
            return cur.lastrowid

    def add_feedback(self, message_id: int, conv_id: str, rating: int, comment: str = "") -> None:
        with self.tx() as c:
            c.execute("DELETE FROM feedback WHERE message_id=?", (message_id,))
            c.execute("INSERT INTO feedback(message_id,conv_id,ts,rating,comment) VALUES(?,?,?,?,?)",
                      (message_id, conv_id, time.time(), rating, comment[:500]))

    def conversation_messages(self, conv_id: str) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM messages WHERE conv_id=? ORDER BY id", (conv_id,))]

    def list_conversations(self, limit: int = 200) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM conversations ORDER BY started_at DESC LIMIT ?", (limit,))]

    def delete_conversation(self, conv_id: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM feedback WHERE conv_id=?", (conv_id,))
            c.execute("DELETE FROM messages WHERE conv_id=?", (conv_id,))
            c.execute("DELETE FROM conversations WHERE id=?", (conv_id,))

    def purge_older_than(self, days: int) -> int:
        """Retencja zapisów rozmów (RODO art. 5 ust. 1 lit. e). Liczniki zagregowane pozostają."""
        cutoff = time.time() - days * 86400
        with self.tx() as c:
            ids = [r["id"] for r in c.execute("SELECT id FROM conversations WHERE started_at<?", (cutoff,)).fetchall()]
            c.execute("DELETE FROM feedback WHERE conv_id IN (SELECT id FROM conversations WHERE started_at<?)", (cutoff,))
            c.execute("DELETE FROM messages WHERE conv_id IN (SELECT id FROM conversations WHERE started_at<?)", (cutoff,))
            c.execute("DELETE FROM messages WHERE ts<?", (cutoff,))
            c.execute("DELETE FROM conversations WHERE started_at<?", (cutoff,))
            c.execute("DELETE FROM auth_attempts WHERE ts<?", (time.time() - 7 * 86400,))
        return len(ids)

    def purge_all_conversations(self) -> None:
        with self.tx() as c:
            for t in ("feedback", "messages", "conversations"):
                c.execute(f"DELETE FROM {t}")

    # ------------------------------------------------------------------ statystyki zagregowane
    def bump(self, kind: str, key: str, n: int = 1) -> None:
        day = today_str()
        self.ex("INSERT INTO stats_daily(day,kind,key,n) VALUES(?,?,?,?) ON CONFLICT(day,kind,key) DO UPDATE SET n=n+?",
                (day, kind, key, n, n))

    def stats(self, kind: str, since_day: str | None = None) -> list[dict]:
        sql = "SELECT day,key,n FROM stats_daily WHERE kind=?"
        args: list = [kind]
        if since_day:
            sql += " AND day>=?"
            args.append(since_day)
        return [dict(r) for r in self.q(sql + " ORDER BY day", args)]

    def stat_today(self, kind: str, key: str) -> int:
        r = self.q1("SELECT n FROM stats_daily WHERE day=? AND kind=? AND key=?", (today_str(), kind, key))
        return int(r["n"]) if r else 0

    # ------------------------------------------------------------------ audyt i logowanie administratora
    def audit(self, action: str, detail: str = "") -> None:
        self.ex("INSERT INTO audit(ts,action,detail) VALUES(?,?,?)", (time.time(), action, detail[:500]))

    def list_audit(self, limit: int = 300) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]

    def record_auth_attempt(self, ok: bool) -> None:
        self.ex("INSERT INTO auth_attempts(ts,ok) VALUES(?,?)", (time.time(), 1 if ok else 0))

    def recent_failed_attempts(self, window_s: int) -> tuple[int, float]:
        """Liczba nieudanych prób logowania w oknie czasowym i czas ostatniej nieudanej próby."""
        rows = self.q("SELECT ts FROM auth_attempts WHERE ok=0 AND ts>? ORDER BY ts", (time.time() - window_s,))
        return len(rows), (rows[-1]["ts"] if rows else 0.0)
