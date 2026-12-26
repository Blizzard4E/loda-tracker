"""A pretend Vercel for the tests: the few API calls app/vercel.py makes, and the page it "deploys".
With a local Postgres and node the uploaded files really run (web/test/serve.mjs)."""
import base64, json, os, shutil, subprocess, tempfile, threading, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

SERVE = Path(__file__).resolve().parents[1] / "web" / "test" / "serve.mjs"
TOKEN = "MARKERtoken0123456789"


class FakeVercel:
    def __init__(self, pg=None):
        self.pg, self.projects, self.calls, self.site, self.dir = pg, {}, [], None, None
        self.fail = {}          # {"POST /v13/deployments": 500}
        self.state = "READY"
        self.login_wall = 0     # 1: until ssoProtection is null, 2: always
        self.store_as = None    # pretend a secret was stored as another type
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def handle_any(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
                path = urllib.parse.urlsplit(self.path).path
                fake.query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                code, answer = fake.answer(self.command, path, body, self.headers.get("Authorization"))
                raw = json.dumps(answer).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            do_GET = do_POST = do_PATCH = do_DELETE = handle_any
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = f"http://127.0.0.1:{self.server.server_port}"

    def answer(self, method, path, body, auth):
        self.calls.append((method, path, body))
        if auth != "Bearer " + TOKEN:
            return 403, {"error": {"code": "forbidden", "message": "MARKER text from Vercel"}}
        for call, code in self.fail.items():
            if f"{method} {path}".startswith(call):
                return code, {"error": {"message": "MARKER text from Vercel"}}
        parts = path.strip("/").split("/")
        if path == "/v2/user":
            return 200, {"user": {"id": "u", "defaultTeamId": "team_1"}}
        if (method, path) == ("POST", "/v11/projects"):
            new = f"prj_{len(self.projects) + 1}"
            self.projects[new] = dict(body, env={})
            return 200, {"id": new, "name": body["name"]}
        if (method, path) == ("GET", "/v9/projects"):
            return 200, {"projects": [{"id": i, "name": p["name"]} for i, p in self.projects.items()
                                      if self.query.get("search", "") in p["name"]]}
        project = self.projects.get(parts[2]) if parts[1] == "projects" else self.projects.get((body or {}).get("project", "prj_1"))
        if project is None:
            return 404, {}
        if method == "GET" and path == f"/v9/projects/{parts[2]}":
            return 200, {"id": parts[2], "name": project["name"]}
        if method == "GET" and path.endswith("/env"):
            return 200, {"envs": [{"key": k, "type": e["type"]} for k, e in project["env"].items()]}
        if method == "POST" and path.endswith("/env"):
            if body["key"] in project["env"] and self.query.get("upsert") != "true":
                return 400, {"error": {"code": "ENV_CONFLICT"}}
            project["env"][body["key"]] = body
            return 201, {"created": {"key": body["key"], "type": self.store_as or body["type"]}, "failed": []}
        if method == "POST" and path == "/v13/deployments":
            project["files"] = {f["file"]: base64.b64decode(f["data"]) for f in body["files"]}
            if self.pg and shutil.which("node"):
                self.run(project)
            return 200, {"id": "dpl_1", "readyState": "QUEUED"}
        if path == "/v13/deployments/dpl_1":
            return 200, {"id": "dpl_1", "readyState": self.state}
        if path.endswith("/domains"):
            return 200, {"domains": [{"name": project["name"] + "-git-main-someone.vercel.app"},
                                     {"name": project["name"] + ".vercel.app"}]}
        if method == "PATCH":
            project.update(body)
            return 200, {}
        if method == "DELETE":
            del self.projects[parts[2]]
            self.stop()
            return 204, {}
        return 404, {}

    def run(self, project):
        self.stop()
        self.dir = tempfile.mkdtemp()
        for name, raw in project["files"].items():
            p = Path(self.dir, name)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
        url = urllib.parse.urlsplit(project["env"]["LODA_READER_URL"]["value"])
        local = url._replace(netloc=f"{url.username}:{url.password}@localhost:{self.pg.port}").geturl()
        self.process = subprocess.Popen(["node", str(SERVE)], stdout=subprocess.PIPE, text=True,
                                        env=dict(os.environ, LODA_READER_URL=local, LODA_DIST=self.dir,
                                                 NODE_EXTRA_CA_CERTS=self.pg.cert))
        self.site = self.process.stdout.readline().strip()

    def visit(self, url):
        """Instead of vercel._visit: what a visitor without a login gets."""
        u = urllib.parse.urlsplit(url)
        project = next((p for p in self.projects.values() if p["name"] + ".vercel.app" == u.netloc), None)
        assert project, url
        if self.login_wall == 2 or (self.login_wall and project["ssoProtection"]):
            r = requests.Response()
            r.status_code, r._content = 302, b""
            return r
        if self.site:
            return requests.get(self.site + url.split(u.netloc)[1], timeout=20)
        r = requests.Response()
        r.status_code = 200
        r.headers["Content-Security-Policy"] = "default-src 'none'"
        r._content = b'{"items": [1]}' if "/api/" in url else b"<title>Shared orders</title>"
        return r

    def stop(self):
        if self.site:
            self.process.terminate()
            self.process.communicate()
            shutil.rmtree(self.dir, ignore_errors=True)
            self.site = None

    def close(self):
        self.stop()
        self.server.shutdown()
        self.server.server_close()
