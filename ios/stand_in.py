"""Try "Loda Tracker.js" on this PC: python ios/stand_in.py <folder for pictures> [phone] [flat] [nofile] [deaf]
Everything around it is made up: the Loda site, a throwaway Postgres in place of Neon (needs LODA_PG_BIN), and Vercel."""
import http.server, json, os, subprocess, sys, threading, urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "tests"), str(HERE.parent / "app")]
import pg8000.native

import fake_vercel
import pg_local
import test_web
from test_neon import DSN, neon

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
pg = pg_local.Server()
try:
    fake, site = fake_vercel.FakeVercel(pg), test_web.Site()

    class Visit(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            r = fake.visit(urllib.parse.unquote(self.path.split("?", 1)[1]))
            self.send_response(r.status_code)
            self.send_header("Content-Security-Policy", r.headers.get("Content-Security-Policy", ""))
            self.end_headers()
            self.wfile.write(r.content)

    visits = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Visit)
    threading.Thread(target=visits.serve_forever, daemon=True).start()
    c = pg8000.native.Connection("owner", password=pg_local.PASSWORD, host="localhost", port=pg.port, database="postgres")
    c.run(neon.SCHEMA)
    neon._write(c, json.loads((HERE / "test-online.json").read_text("utf-8")), [])
    c.close()
    code = subprocess.run(["node", str(HERE / "stand-in-app.mjs"), site.url, str(out), *sys.argv[2:]], env=dict(
        os.environ, LODA_DSN=DSN, LODA_PORT=str(pg.port), LODA_VERCEL=fake.api, LODA_TOKEN=fake_vercel.TOKEN,
        LODA_SITES=f"http://127.0.0.1:{visits.server_port}/")).returncode
    fake.close()
finally:
    pg.close()
os._exit(code)
