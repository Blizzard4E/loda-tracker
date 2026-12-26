"""Online backup in the user's own Neon (Postgres) database, which the sharing page reads from.

Optional: with no Neon connected nothing here touches the network. Errors reach the user as a
NeonError message written here; driver errors are never passed on, they could name the login.
"""
import contextlib, json, re, secrets, ssl, threading, time, urllib.parse
from datetime import datetime

import certifi
import pg8000.native as pg
import scramp

import credentials
import store

HOST = r"[a-z0-9.-]+\.neon\.tech"
READER = "loda_reader"


class NeonError(Exception):
    """Safe to show as it is."""


# ---------- the connection ----------
def parse(text):
    """Clean up what was pasted. Returns the connection string to keep, or raises NeonError."""
    m = re.search(r"postgres(?:ql)?://[^\s'\"]+", text or "")
    if not m:
        raise NeonError("That isn't a connection string. It starts with postgresql://")
    try:
        u = urllib.parse.urlsplit(m[0])
        host, user, password, name = u.hostname or "", u.username, u.password, u.path.strip("/")
    except ValueError:
        raise NeonError("That connection string isn't complete. Copy the whole line again.") from None
    if not re.fullmatch(HOST, host):
        raise NeonError("That connection string isn't from Neon. The address in it ends with neon.tech")
    if not user or not password or not name:
        raise NeonError("That connection string isn't complete. Copy the whole line again.")
    if not password.strip("*"):
        raise NeonError("The password in it is hidden. Click Show password in Neon, then copy it again.")
    host = host.replace("-pooler.", ".", 1)  # setting up tables wants the direct address
    return f"postgresql://{user}:{password}@{host}/{name}"


def host_of(dsn):
    return urllib.parse.urlsplit(dsn).hostname


def _open(dsn):
    u = urllib.parse.urlsplit(dsn)
    return pg.Connection(urllib.parse.unquote(u.username), password=urllib.parse.unquote(u.password),
                         host=u.hostname, port=u.port or 5432, database=urllib.parse.unquote(u.path.strip("/")),
                         ssl_context=ssl.create_default_context(cafile=certifi.where()), timeout=20,
                         application_name="loda-tracker")


@contextlib.contextmanager
def _tx(dsn):
    """One connection, one transaction: everything inside happens, or nothing does."""
    c = None
    try:
        c = _open(dsn)
        c.run("START TRANSACTION")
        yield c
        c.run("COMMIT")
    except (pg.Error, OSError) as e:
        raise NeonError(_explain(e)) from None
    except scramp.ScramException:  # how Neon answers for a database that isn't there, or a wrong password
        raise NeonError("Neon didn't accept that login. Copy the connection string again and paste the whole line.") from None
    finally:
        if c is not None:
            with contextlib.suppress(Exception):
                c.close()


def _explain(e):
    info = e.args[0] if isinstance(e, pg.DatabaseError) and e.args and isinstance(e.args[0], dict) else {}
    code = info.get("C", "")
    if code.startswith("28"):
        return "Neon didn't accept that password. Copy the connection string again and paste the whole line."
    if code == "3D000":
        return "That database no longer exists in Neon. Copy the connection string again."
    if code == "42P01":
        return "The backup is gone from your Neon database. Disconnect, then connect again to make a new one."
    if code == "42501":
        return "That Neon login isn't allowed to set up the backup. Use the database owner's connection string."
    if code == "53100":
        return "Your Neon database is full. Free up space in Neon, or connect a new project."
    if code:
        return f"Neon refused the request (code {code})."
    if isinstance(e, ssl.SSLError):
        return "The secure connection to Neon could not be checked, so nothing was sent."
    return "Neon can't be reached. Check the internet connection and try again."


# ---------- the database ----------
# get_share is the only thing the sharing page can use, so every sharing rule is in it: the items
# with at least one of the link's tags, and on them only the tags the link allows. A link that is
# unknown, turned off or has nothing to show gives the same answer: null.
SCHEMA = """
CREATE TABLE IF NOT EXISTS public.loda_backup (
  id int PRIMARY KEY CHECK (id = 1), data jsonb NOT NULL, saved_at timestamptz NOT NULL);
CREATE TABLE IF NOT EXISTS public.loda_items (
  no text PRIMARY KEY, item jsonb NOT NULL, tags text[] NOT NULL);
CREATE TABLE IF NOT EXISTS public.loda_shares (
  id text PRIMARY KEY, all_tags boolean NOT NULL DEFAULT false, tags text[] NOT NULL DEFAULT '{}',
  created timestamptz NOT NULL DEFAULT now(), revoked timestamptz);
REVOKE ALL ON public.loda_backup, public.loda_items, public.loda_shares FROM PUBLIC;
CREATE OR REPLACE FUNCTION public.get_share(link text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
  WITH s AS (SELECT all_tags, tags FROM public.loda_shares WHERE id = link AND revoked IS NULL),
  b AS (SELECT data->'tags' AS known, data->'checked_at' AS checked FROM public.loda_backup),
  shown AS (
    SELECT i.item, b.checked,
      (SELECT jsonb_agg(jsonb_build_object('name', b.known->t->'name', 'color', b.known->t->'color')
                        ORDER BY lower(b.known->t->>'name'))
       FROM unnest(i.tags) t WHERE (s.all_tags OR t = ANY (s.tags)) AND b.known ? t) AS tags
    FROM public.loda_items i, s, b
    WHERE cardinality(i.tags) > 0 AND (s.all_tags OR i.tags && s.tags))
  SELECT jsonb_build_object('updated', (SELECT checked FROM b), 'items',
    jsonb_agg(item || jsonb_build_object('tags', coalesce(tags, '[]'))
              ORDER BY item->>'changed_at' DESC NULLS LAST, item->>'no'))
  FROM shown HAVING count(*) > 0
$fn$;
REVOKE ALL ON FUNCTION public.get_share(text) FROM PUBLIC;
"""


def existing(dsn):
    """When the backup already in this database was saved, or None."""
    with _tx(dsn) as c:
        if c.run("SELECT to_regclass('public.loda_backup') IS NULL")[0][0]:
            return None
        r = c.run("SELECT saved_at FROM public.loda_backup")
        return r[0][0].astimezone().isoformat(timespec="seconds") if r else None


def read_backup(dsn):
    with _tx(dsn) as c:
        r = c.run("SELECT data FROM public.loda_backup")
    if not r:
        raise NeonError("There is no backup in that database.")
    return r[0][0]


def _write(c, data, items):
    c.run("INSERT INTO public.loda_backup VALUES (1, CAST(:d AS jsonb), now()) "
          "ON CONFLICT (id) DO UPDATE SET data = excluded.data, saved_at = excluded.saved_at",
          d=json.dumps(data))
    c.run("DELETE FROM public.loda_items")
    c.run("INSERT INTO public.loda_items SELECT x->>'no', x->'item', ARRAY(SELECT jsonb_array_elements_text(x->'tags')) "
          "FROM jsonb_array_elements(CAST(:i AS jsonb)) x",
          i=json.dumps([{"no": item["no"], "item": item, "tags": tags} for item, tags in items]))


def _sync(c):
    """Take in what another device saved, then save the result. The row stays locked until the transaction
    ends, so two devices can't do this at once. Returns (what was saved, whether anything here changed)."""
    r = c.run("SELECT data FROM public.loda_backup WHERE id = 1 FOR UPDATE")
    changed = store.merge_online(r[0][0]) if r else False
    data, items = store.export_data()
    data["sync_id"] = (r and r[0][0].get("sync_id")) or secrets.token_hex(8)
    _write(c, data, items)
    return data, changed


def sync(dsn):
    """Make this device and the online copy the same. Returns whether anything here changed."""
    with _tx(dsn) as c:
        data, changed = _sync(c)
    store.save_synced(json.loads(json.dumps(data)))
    return changed


def set_up(dsn, replace=False):
    """Make the tables. replace: put this PC's data over an old backup; the links made for it stop."""
    with _tx(dsn) as c:
        c.run(SCHEMA)
        if replace:
            _stop_sharing(c)
            data, items = store.export_data()
            data["sync_id"] = secrets.token_hex(8)  # new, so other devices don't take what is missing for deleted
            _write(c, data, items)
    if replace:
        store.save_synced(json.loads(json.dumps(data)))


def _has_reader(c):
    return bool(c.run("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :r", r=READER))


def _stop_sharing(c):
    c.run("UPDATE public.loda_shares SET revoked = now() WHERE revoked IS NULL")
    c.run("UPDATE public.loda_backup SET data = data #- '{settings,vercel}'")
    if _has_reader(c):
        c.run(f"REVOKE ALL ON FUNCTION public.get_share(text) FROM {READER}")
        c.run(f"ALTER ROLE {READER} NOLOGIN PASSWORD '{secrets.token_urlsafe(32)}'")


def stop_sharing(dsn):
    """Turn off every link and lock out the sharing page. The backup stays."""
    with _tx(dsn) as c:
        _stop_sharing(c)


def allow_page(dsn):
    """Give the sharing page a fresh login that can run get_share and nothing else. Returns its connection string."""
    password = secrets.token_urlsafe(32)
    with _tx(dsn) as c:
        c.run(f"{'ALTER' if _has_reader(c) else 'CREATE'} ROLE {READER} LOGIN NOINHERIT PASSWORD '{password}'")
        c.run(f"GRANT USAGE ON SCHEMA public TO {READER}")
        c.run(f"GRANT EXECUTE ON FUNCTION public.get_share(text) TO {READER}")
    u = urllib.parse.urlsplit(dsn)
    host = u.hostname.replace(".", "-pooler.", 1)  # the shared address suits a function that connects per visit
    return f"postgresql://{READER}:{password}@{host}{u.path}?sslmode=verify-full"


def shares(dsn):
    """The links that work, newest first."""
    with _tx(dsn) as c:
        rows = c.run("SELECT id, all_tags, tags, created FROM public.loda_shares WHERE revoked IS NULL "
                     "ORDER BY created DESC, id")
    return [{"id": i, "all_tags": a, "tags": t, "created": d.astimezone().isoformat(timespec="seconds")}
            for i, a, t, d in rows]


def add_share(dsn, tag_ids, all_tags):
    """A link for these tags, or for all of them, which has to be asked for on its own."""
    tag_ids = sorted(set(tag_ids or []))
    if bool(all_tags) == bool(tag_ids):
        raise NeonError("Pick at least one tag, or All tags.")
    if not set(tag_ids) <= store.tags().keys():
        raise NeonError("One of those tags no longer exists.")
    link = secrets.token_urlsafe(24)  # 192 random bits
    with _tx(dsn) as c:
        data, _ = _sync(c)  # so the link never shows an older state
        if not set(tag_ids) <= store.tags().keys():
            raise NeonError("Your tags just changed on another device. Pick them again.")
        c.run("INSERT INTO public.loda_shares (id, all_tags, tags) VALUES (:i, :a, "
              "ARRAY(SELECT jsonb_array_elements_text(CAST(:t AS jsonb))))", i=link, a=bool(all_tags), t=json.dumps(tag_ids))
    store.save_synced(json.loads(json.dumps(data)))
    return link


def end_share(dsn, link):
    with _tx(dsn) as c:
        c.run("UPDATE public.loda_shares SET revoked = now() WHERE id = :i AND revoked IS NULL", i=link)


def delete_all(dsn):
    with _tx(dsn) as c:
        _stop_sharing(c)
        c.run("DROP FUNCTION public.get_share(text)")
        c.run("DROP TABLE public.loda_backup, public.loda_items, public.loda_shares")
        if _has_reader(c):
            c.run("SAVEPOINT r")
            try:
                c.run(f"REVOKE ALL ON SCHEMA public FROM {READER}")
                c.run(f"DROP ROLE {READER}")
            except pg.DatabaseError:  # used by something else too; it is already locked out
                c.run("ROLLBACK TO r")


# ---------- keeping it up to date ----------
class Sync:
    """Brings this device and the online copy in step: at the start, before a check and after each change.
    In the background and one at a time.
    A failure is kept as `pending` and tried again at the next change, check or app start."""
    DELAY = 3  # seconds, so a burst of edits is one upload

    def __init__(self):
        self.lock = threading.RLock()  # held for anything that talks to the database
        self.busy = False
        self.error = None
        self._wake = threading.Event()
        self.taken = 0  # goes up whenever another device's changes arrived here
        self._asked = 0
        self._new = None  # a pasted connection string waiting for "restore or replace?"

    # --- state ---
    def state(self):
        n = store.settings().get("neon") or {}
        return {"supported": credentials.SUPPORTED, "connected": bool(n), "host": n.get("host"),
                "backed_up_at": n.get("backed_up_at"), "pending": bool(n.get("pending")),
                "busy": self.busy, "error": self.error, "taken": self.taken}

    def dsn(self):
        d = credentials.load_secret("neon")
        if not d:
            raise NeonError("The saved Neon login can't be read any more. Disconnect, then connect again.")
        return d

    def _save(self, **changes):
        n = store.settings().get("neon")
        if n:
            store.save_settings(neon=dict(n, **changes))

    # --- background uploads ---
    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()
        self.look()

    def look(self):
        """See if another device changed something, at most once a minute."""
        if store.settings().get("neon") and time.time() - self._asked > 60:
            self._asked = time.time()
            self._wake.set()

    def changed(self):
        """Never raises: orders and checks must work the same whatever happens here."""
        try:
            n = store.settings().get("neon")
            if n:
                if not n.get("pending"):
                    self._save(pending=True)
                self._wake.set()
        except Exception as e:
            print("backup:", type(e).__name__, flush=True)

    def _loop(self):
        while True:
            self._wake.wait()
            time.sleep(self.DELAY)
            self._wake.clear()
            self.upload()

    def upload(self):
        with self.lock:
            if not store.settings().get("neon"):
                return
            self.busy = True
            try:
                self._asked = time.time()
                if sync(self.dsn()):
                    self.taken += 1
                self.error = None
                self._save(pending=self._wake.is_set(), backed_up_at=datetime.now().isoformat(timespec="seconds"))
            except (NeonError, store.DataError) as e:
                self.error = str(e)
            except Exception as e:
                self.error = "The backup didn't work this time."
                print("backup:", type(e).__name__, flush=True)
            finally:
                self.busy = False

    # --- connect and disconnect ---
    def connect(self, text=None, choice=None):
        """Returns {"exists": time, "online" and "here": amounts} when the database already has a backup: call again with
        choice "combine", "restore" or "replace". Nothing is changed or kept before that."""
        with self.lock:
            if not credentials.SUPPORTED:
                raise NeonError("Connecting is only available on Windows.")
            if store.settings().get("neon"):
                raise NeonError("Neon is already connected.")
            dsn = parse(text) if text is not None else self._new
            if not dsn or choice not in (None, "combine", "restore", "replace"):
                raise NeonError("Paste the connection string again.")
            saved_at = existing(dsn)
            if saved_at and not choice:
                self._new = dsn
                there = read_backup(dsn)
                online, here = store.amount(there["orders"], there["tags"]), store.amount(store.orders(), store.tags())
                return {"exists": saved_at, "online": online, "here": here}
            if choice == "restore":
                data = read_backup(dsn)
                set_up(dsn)
                store.import_data(data)
                store.save_synced(data)
            elif choice == "combine":
                set_up(dsn)
                store.forget_synced()  # nothing agreed on yet: everything from both sides is kept
                sync(dsn)
            else:
                set_up(dsn, replace=True)
            credentials.save_secret("neon", dsn)
            store.save_settings(neon={"host": host_of(dsn), "pending": False,
                                      "backed_up_at": saved_at if choice == "restore"
                                      else datetime.now().isoformat(timespec="seconds")})
            self._new = self.error = None
            return {"ok": True}

    def cancel(self):
        self._new = None

    def disconnect(self, delete=False):
        with self.lock:
            s = store.settings()
            if delete:
                delete_all(self.dsn())
            elif s.get("vercel") and credentials.load_secret("neon"):
                stop_sharing(self.dsn())  # if this fails the links still work, so stay connected and say so
            credentials.clear_secret("neon")
            store.save_settings(neon=None, vercel=None)
            store.forget_synced()
            self.error = None
