"""The optional sharing page on the user's own Vercel account. Needs Neon (see neon.py).

Setting up makes one project, gives it the loda_reader login as a write-only secret and uploads the
built page from web/dist. The token is used for that and never saved. Errors reach the user as a
VercelError message written here, never as Vercel's own text.
"""
import base64, json, os, re, secrets, sys, time

import requests

import neon
import store

API = "https://api.vercel.com"
WEB = os.path.join(sys._MEIPASS, "web") if hasattr(sys, "_MEIPASS") else \
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "dist")
BUILD_LIMIT = 300  # seconds
# Vercel's region next to each Neon region, so opening a link doesn't cross the world for every query
REGIONS = {"us-east-1": "iad1", "us-east-2": "cle1", "us-west-2": "pdx1", "eu-central-1": "fra1", "eu-west-2": "lhr1",
           "ap-southeast-1": "sin1", "ap-southeast-2": "syd1", "sa-east-1": "gru1"}


class VercelError(Exception):
    """Safe to show as it is."""


class _Client:
    def __init__(self, token):
        token = (token or "").strip()
        if not re.fullmatch(r"[\w.-]{20,300}", token):
            raise VercelError("That isn't a Vercel token. Copy the whole token and paste it here.")
        self._token = token
        self.team = None
        r = self("GET", "/v2/user", ok=(200, 403))
        self.team = (r.get("user") or {}).get("defaultTeamId")
        if not r.get("user"):  # a token for one team can't read the user
            teams = self("GET", "/v2/teams").get("teams") or []
            if not teams:
                raise VercelError("That token can't create projects. Make a new one with access to your account.")
            self.team = teams[0]["id"]

    def _auth(self, request):
        request.headers["Authorization"] = "Bearer " + self._token
        return request

    def __call__(self, method, path, body=None, ok=(200, 201, 202, 204)):
        try:
            r = requests.request(method, API + path, json=body, auth=self._auth, timeout=60, allow_redirects=False,
                                 params={"teamId": self.team} if self.team else None)
            answer = r.json() if r.content else {}
        except ValueError:
            answer = {}
        except requests.RequestException:
            raise VercelError("Vercel can't be reached. Check the internet connection and try again.") from None
        if r.status_code in ok:
            return answer if isinstance(answer, dict) else {}
        if r.status_code in (401, 403):
            raise VercelError("Vercel didn't accept that token. Make a new one and paste it here.")
        if r.status_code in (402, 429):
            raise VercelError("Your Vercel account has reached a limit. Check it on vercel.com, then try again.")
        raise VercelError(f"Vercel refused the request (code {r.status_code}).")


def files(neon_host=""):
    """The built page, ready to send. The function runs in the region closest to the database."""
    out = []
    for folder, _, names in os.walk(WEB):
        for n in sorted(names):
            path = os.path.join(folder, n)
            with open(path, "rb") as f:
                raw = f.read()
            name = os.path.relpath(path, WEB).replace(os.sep, "/")
            if name == "vercel.json":
                region = next((v for k, v in REGIONS.items() if f".{k}." in neon_host), None)
                if region:
                    raw = json.dumps(dict(json.loads(raw), regions=[region])).encode()
            out.append({"file": name, "data": base64.b64encode(raw).decode(), "encoding": "base64"})
    if not any(f["file"] == "index.html" for f in out):
        raise VercelError("The sharing page is missing from this copy of Loda Tracker. Install it again.")
    return out


# ---------- setting up ----------
def _visit(url):
    """Open an address like any visitor, without a login. None if it isn't the page."""
    try:
        return requests.get(url, timeout=30, allow_redirects=False, headers={"Cache-Control": "no-cache"})
    except requests.RequestException:
        return None


def _page_opens(url):
    r = _visit(url + "/s/check")
    return bool(r is not None and r.status_code == 200 and "<title>Shared orders</title>" in r.text
                and "default-src 'none'" in r.headers.get("Content-Security-Policy", ""))


def _until(test, seconds):
    end = time.time() + seconds
    while not test():
        if time.time() > end:
            return False
        time.sleep(2)
    return True


def _data_arrives(url, dsn):
    """Try a real link for a moment. With no tagged orders yet there is nothing to try with."""
    if not store.shared_items():
        return True
    link = neon.add_share(dsn, [], True)
    try:
        def works():
            r = _visit(f"{url}/api/share?id={link}")
            try:
                return bool(r is not None and r.status_code == 200 and r.json()["items"])
            except (ValueError, TypeError, KeyError):
                return False
        return _until(works, 30)
    finally:
        neon.end_share(dsn, link)


def set_up(token, dsn):
    """Create the project and put the page online. Returns what to remember: {"url", "project", "team"}.
    If any step fails, the project and the database login made for it are removed again."""
    page = files(neon.host_of(dsn))
    call = _Client(token)
    name = "loda-share-" + secrets.token_hex(3)
    project = call("POST", "/v11/projects", {
        "name": name, "framework": None,
        # the project's own address opens for anyone; Vercel's other addresses for it stay behind its login
        "ssoProtection": {"deploymentType": "prod_deployment_urls_and_all_previews"}})["id"]
    try:
        made = call("POST", f"/v10/projects/{project}/env", {
            "key": "LODA_READER_URL", "value": neon.allow_page(dsn), "type": "sensitive", "target": ["production"]})
        created = made.get("created") or {}
        if (created[0] if isinstance(created, list) and created else created).get("type") != "sensitive":
            raise VercelError("Vercel didn't store the database login as a secret, so the setup was stopped.")
        run = call("POST", "/v13/deployments", {
            "name": name, "project": project, "target": "production", "files": page,
            "projectSettings": {"framework": None}})["id"]
        state = {}

        def built():
            state["now"] = call("GET", f"/v13/deployments/{run}").get("readyState")
            return state["now"] in ("READY", "ERROR", "CANCELED")
        if not _until(built, BUILD_LIMIT) or state["now"] != "READY":
            raise VercelError("Vercel couldn't put the page online. Try again later.")
        domains = [d["name"] for d in call("GET", f"/v9/projects/{project}/domains").get("domains", [])
                   if d["name"].endswith(".vercel.app") and not d.get("redirect")]
        if not domains:
            raise VercelError("Vercel gave the page no address. Try again later.")
        url = "https://" + min(domains, key=len)
        if not _until(lambda: _page_opens(url), 20):
            call("PATCH", f"/v9/projects/{project}", {"ssoProtection": None})  # it asks visitors to log in
            if not _until(lambda: _page_opens(url), 40):
                raise VercelError("The page is online but doesn't open without a Vercel login, so the setup was undone.")
        if not _data_arrives(url, dsn):
            raise VercelError("The page is online but can't read from Neon, so the setup was undone. Try again.")
        return {"url": url, "project": project, "team": call.team}
    except BaseException:
        for undo in (lambda: neon.stop_sharing(dsn), lambda: call("DELETE", f"/v9/projects/{project}")):
            try:
                undo()
            except Exception as e:
                print("sharing page, undoing:", type(e).__name__, flush=True)
        raise


def delete_project(token, project, team=None):
    call = _Client(token)
    call.team = team or call.team
    call("DELETE", f"/v9/projects/{project}", ok=(200, 204, 404))
