# SPDX-License-Identifier: BSD-2-Clause
"""Process-level FvwmCommand controls. The socket belongs only to this fixture."""
import json
import socket
import subprocess
import time
from contextlib import closing
from pathlib import Path

QUERY = '{"version":1,"id":"one","method":"query","resource":"files"}'
ADMIT = {"version": 1, "id": "readonly", "method": "set_mode", "mode": "read-only"}
GRANTED = {"version": 1, "id": "readonly", "status": "ok", "result": {"read_only": True}}
OK = {"version": 1, "id": "one", "status": "ok", "result": {"integer": 9007199254740993}}
DENIED = {"version": 1, "id": "one", "status": "error", "error": {"code": "denied"}}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def line(conn):
    data = bytearray()
    while len(data) <= 4096:
        part = conn.recv(1)
        require(part, "client closed early")
        if part == b'\n':
            return bytes(data)
        data.extend(part)
    raise ValueError("request too long")


def reply(conn, fields):
    data = json.dumps({"reply": fields}, separators=(',', ':')).encode() + b'\n'
    conn.sendall(data[:13])
    conn.sendall(data[13:])


def check(client, endpoint, version):
    # Deliberately poison discovery. The fixture must use only its explicit path.
    env = {"FVWMMFL_SOCKET": "/tmp/X0", "FVWMMFL_SOCKET_PATH": "/tmp", "DISPLAY": ":0"}
    path = str(endpoint)
    argv = [client, "-f", "/tmp/f", "--request", QUERY]
    require(len(QUERY.encode()) == 60, "fixture length")
    result = subprocess.run([client, "--version"], env=env, capture_output=True, timeout=3)
    require((result.returncode, result.stdout, result.stderr) ==
            (0, f"FvwmCommand {version}\n".encode(), b""), result)
    result = subprocess.run(argv, env=env, capture_output=True, timeout=3)
    require(result.returncode == 1 and not result.stdout and
            b"unable to connect" in result.stderr, result)
    with closing(socket.socket(socket.AF_UNIX)) as server:
        server.bind(path)
        server.listen(1)
        server.settimeout(3)
        for bad in (["Quit"], ["--request", QUERY], ["-f", "/tmp/X0", "--request", QUERY],
                    ["-f", "/tmp/f", "--request", QUERY[:-1]], ["-f", "/tmp/f", "--request",
                    QUERY.replace("query", "action")], [*argv[1:], "Quit"]):
            result = subprocess.run([client, *bad], env=env, capture_output=True, timeout=3)
            require(result.returncode == 1 and not result.stdout and
                    b"request not permitted" in result.stderr, result)
        print("version, missing endpoint, wrong endpoint, truncation and actions refused as expected")
        for case in ("success", "mode-denied", "wrong-mode-id", "wrong-id", "null-id",
                     "denied", "early-close", "timeout", "reinvocation"):
            start = time.monotonic()
            with subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                try:
                    conn, _ = server.accept()
                    with conn:
                        conn.settimeout(8)
                        conn.sendall(b'{"connection_profile":{}}\n')
                        frame = line(conn)
                        require(frame.startswith(b"request ") and json.loads(frame[8:]) == ADMIT,
                                (case, frame))
                        if case == "mode-denied":
                            reply(conn, dict(GRANTED, result={"read_only": False}))
                        elif case == "wrong-mode-id":
                            reply(conn, dict(GRANTED, id="other"))
                        else:
                            reply(conn, GRANTED)
                            require(line(conn) == b"request " + QUERY.encode(), case)
                            conn.sendall(b'{"echo":{"message":"unsolicited"}}\n')
                            if case == "early-close":
                                conn.shutdown(socket.SHUT_WR)
                            elif case == "wrong-id":
                                reply(conn, dict(OK, id="other"))
                            elif case == "null-id":
                                reply(conn, dict(DENIED, id=None))
                            elif case != "timeout":
                                reply(conn, DENIED if case == "denied" else OK)
                        require(conn.recv(1) == b"", (case, "expected EOF without further writes"))
                    out, err = child.communicate(timeout=2)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
            elapsed = time.monotonic() - start
            success = case in ("success", "reinvocation")
            expected = b""
            if success or case == "denied":
                obj = {"reply": OK if success else DENIED}
                expected = (json.dumps(obj, indent=4, sort_keys=True) + "\n").encode()
            require(out == expected and child.returncode == int(not success), (case, out, err))
            if success:
                require(not err, err)
            else:
                reason = {"mode-denied": b"refused read-only", "denied": b"MFL request refused",
                          "early-close": b"disconnected", "timeout": b"deadline exceeded"}
                require(reason.get(case, b"mismatched request reply") in err, (case, err))
            if case == "timeout":
                require(5.9 <= elapsed < 8, (case, elapsed))
            print(case, child.returncode, len(out), "stdout bytes, EOF and reap", round(elapsed, 3))
    Path(path).unlink()
