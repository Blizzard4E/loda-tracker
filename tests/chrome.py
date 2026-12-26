"""A headless Chrome for tests on a computer without WebView2: the same cdp()/close() as webview2.Browser.
Set LODA_CHROME to a chrome or chrome-headless-shell program."""
import json, os, select, subprocess, time


class Browser:
    def __init__(self, profile, flags):
        r1, self._w = os.pipe()
        self._r, w2 = os.pipe()

        def fds():  # Chrome reads commands from 3 and answers on 4
            a, b = os.dup(r1), os.dup(w2)
            os.dup2(a, 3); os.dup2(b, 4)
        self.p = subprocess.Popen(
            [os.environ["LODA_CHROME"], "--headless", "--remote-debugging-pipe", "--lang=en-US", "--no-first-run",
             "--user-data-dir=" + profile, *flags, "about:blank"],
            preexec_fn=fds, close_fds=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(r1); os.close(w2)
        self._n, self._buf, self._session = 0, b"", None
        target = [t for t in self.cdp("Target.getTargets")["targetInfos"] if t["type"] == "page"][0]
        self._session = self.cdp("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True})["sessionId"]

    def cdp(self, method, params=None, timeout=20):
        self._n += 1
        msg = {"id": self._n, "method": method, "params": params or {}}
        if self._session:
            msg["sessionId"] = self._session
        os.write(self._w, json.dumps(msg).encode() + b"\0")
        end = time.time() + timeout
        while True:
            while b"\0" in self._buf:
                raw, self._buf = self._buf.split(b"\0", 1)
                m = json.loads(raw)
                if m.get("id") == self._n:
                    if "error" in m:
                        raise RuntimeError(f"{method}: {m['error'].get('message')}")
                    return m["result"]
            if not select.select([self._r], [], [], max(0, end - time.time()))[0]:
                raise RuntimeError(f"the browser did not answer ({method})")
            data = os.read(self._r, 1 << 20)
            if not data:
                raise RuntimeError("the browser stopped working")
            self._buf += data

    def peak_mb(self):
        return "?"

    def close(self):
        for fd in (self._w, self._r):
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            self.p.wait(5)
            return True
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(5)
            return False
