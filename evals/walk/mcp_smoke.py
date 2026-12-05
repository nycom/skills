"""Drive mcp-debugger over stdio without a Claude session: checks the tool
contract /walk:debug-walk relies on. Usage: python3 mcp_smoke.py [d1|d3|d7]"""
import json, os, subprocess, sys, pathlib

HERE = pathlib.Path(__file__).resolve().parent
CART = HERE / "cart"
PY = pathlib.Path.home() / ".cache/walk-evals/venv/bin/python"
CMD = ["npx", "-y", "@debugmcp/mcp-debugger@0.27.0", "stdio"]


class Client:
    def __init__(self):
        self.p = subprocess.Popen(CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, cwd=CART)
        self.n = 0

    def rpc(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        if notify:
            return None
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("server closed")
            r = json.loads(line)
            if r.get("id") == self.n:
                return r

    def call(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        if "error" in r:
            return {"_error": r["error"]}
        txt = r["result"]["content"][0]["text"]
        try:
            out = json.loads(txt)
        except ValueError:
            return {"_text": txt}
        if isinstance(out.get("data"), dict):
            out = {**out, **out["data"]}
        return out


def main():
    c = Client()
    c.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "walk-smoke", "version": "0"}})
    c.rpc("notifications/initialized", notify=True)
    tools = [t["name"] for t in c.rpc("tools/list")["result"]["tools"]]
    print("tools", len(tools))
    s = c.call("create_debug_session", language="python", executablePath=str(PY))
    sid = s.get("sessionId")
    print("session", bool(sid), s if not sid else "")
    mode = sys.argv[1] if len(sys.argv) > 1 else "d1"
    bps = {"d1": ("pricing.py", (9, 10)), "d3": ("serve.py", (7,)), "d7": ("pricing.py", (9,))}[mode]
    for line in bps[1]:
        print("bp", line, c.call("set_breakpoint", sessionId=sid,
                                   file=str(CART / bps[0]), line=line).get("success"))
    if mode == "d3":
        st = c.call("start_debugging", sessionId=sid, scriptPath=str(CART / "serve.py"))
    else:
        test = {"d1": "test_bulk_discount", "d7": "test_bad_price"}[mode]
        st = c.call("start_debugging", sessionId=sid, scriptPath=str(CART / "test_cart.py"),
                    testRunner="pytest", testTarget="test_cart.py::" + test)
    print("start", {k: st.get(k) for k in ("success", "state", "pending")})
    trail = []
    w = st
    if st.get("pending"):
        w = c.call("wait_for_stop", sessionId=sid, timeoutMs=15000)
        print("start pending; wait ->", w.get("state"), w.get("pending"))
        if w.get("pending"):
            w = c.call("wait_for_stop", sessionId=sid, timeoutMs=15000)
            print("wait 2 ->", w.get("state"), w.get("pending"))
    if w.get("pending"):
        print("breakpoint not reached")
        w = {"state": "pending"}
    for i in range(8):
        loc = w.get("location") or {}
        snap = w.get("snapshot") or {}
        keep = ("price", "api_key", "qty", "total")
        trail.append((loc.get("line"), "changed" if "changedVariables" in snap else "locals",
                      {k: v for k, v in (snap.get("changedVariables") or snap.get("locals") or {}).items() if k in keep}))
        print("exc", json.dumps(snap.get("exception"))[:200]) if snap.get("exception") else None; print("stop", i, json.dumps(trail[-1], default=str)[:300], sorted(snap), (loc.get("file") or "")[-20:], json.dumps(snap.get("frames") or snap.get("stack") or "")[:200] if i in (0, 3) else "")
        if w.get("state") not in (None, "paused"):
            print("ended", w.get("state"), w.get("exitCode"))
            break
        w = c.call("step_over", sessionId=sid)
        if w.get("pending"):
            print("step pending -> wait")
            w = c.call("wait_for_stop", sessionId=sid, timeoutMs=30000)
            print("wait ->", w.get("state"), w.get("pending"), w.get("exitCode"), str(w.get("lastStop"))[:160])
            if w.get("pending"):
                break
    print("close", c.call("close_debug_session", sessionId=sid).get("success"))
    print("left", c.call("list_debug_sessions"))
    c.p.terminate()


if __name__ == "__main__":
    main()
