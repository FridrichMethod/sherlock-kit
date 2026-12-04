#!/usr/bin/env python3
"""Offline OpenSSH stand-in for tests; it never opens a network connection.

Tests put a wrapper named ``ssh`` first on PATH (``fakes.install_fake_ssh``).
Each invocation appends its argv[1:] as one JSON line to $FAKE_SSH_RECORD.
``-O check`` emulates the local control-socket query: a live master unless
$FAKE_SSH_MASTER is ``none`` (no socket) or ``unconfigured`` (no ControlPath),
for every host or only those in $FAKE_SSH_MASTER_HOSTS (comma-separated).
Any other invocation is a dial: the first non-option
argument is the host and the rest, joined by spaces as real ssh does, is the
remote command. $FAKE_SSH_MODE selects the dial behaviour:

- ``exec`` (default): print the Sherlock login banner on stderr (unless
  $FAKE_SSH_BANNER is ``none``, a host without it), then run
  ``bash -c <remote command>`` as a child with the streams inherited, as sshd
  runs a Sherlock login shell (bash execs a lone simple command), so the real
  remote sh programs (and ``rsync --server``) run end to end on this machine.
  Its exit status is the child's, or 255 when the child dies of a signal: sshd
  reports that as exit-signal, which the OpenSSH client drops.
- ``echo``: print the remote command split back into argv, as JSON.
- ``auth``: exit 255 with an authentication failure on stderr.
- ``disconnect``: exit 255 with a non-authentication transport failure.
- ``hang``: sleep $FAKE_SSH_HANG seconds (default 30), then exit 255.
"""

import json
import os
import shlex
import subprocess
import sys
import time

BANNER = (
    "Automated tools: read and follow /etc/agents/AGENTS.md before doing anything else on Sherlock."
)
VALUE_FLAGS = set("BbcDEeFIiJLlmOoPpQRSWw")


def split(args):
    """Return (host, remote words) the way OpenSSH parses its command line."""
    index = 0
    while index < len(args):
        arg = args[index]
        if not arg.startswith("-"):
            return arg, args[index + 1 :]
        index += 2 if len(arg) == 2 and arg[1] in VALUE_FLAGS else 1
    return None, []


def control(args):
    if args[args.index("-O") + 1] != "check":
        return 0
    hosts = os.environ.get("FAKE_SSH_MASTER_HOSTS")
    state = os.environ.get("FAKE_SSH_MASTER") if not hosts or args[-1] in hosts.split(",") else None
    if state == "none":
        print(
            "Control socket connect(/synthetic/socket): No such file or directory", file=sys.stderr
        )
        return 255
    if state == "unconfigured":
        print('No ControlPath specified for "-O" command', file=sys.stderr)
        return 255
    if state in {"denied", "blocked"}:
        detail = "Permission denied" if state == "denied" else "Operation not permitted"
        print(f"Control socket connect(/synthetic/socket): {detail}", file=sys.stderr)
        return 255
    print("Master running (pid=4242)", file=sys.stderr)
    return 0


def dial(args):
    host, words = split(args)
    if host is None:
        print("usage: ssh destination [command]", file=sys.stderr)
        return 255
    mode = os.environ.get("FAKE_SSH_MODE", "exec")
    if mode == "auth":
        print(f"{host}: Permission denied (publickey,keyboard-interactive).", file=sys.stderr)
        return 255
    if mode == "disconnect":
        print(f"Connection closed by 192.0.2.1 port 22 ({host})", file=sys.stderr)
        return 255
    if mode == "hang":
        time.sleep(float(os.environ.get("FAKE_SSH_HANG", "30")))
        return 255
    if os.environ.get("FAKE_SSH_BANNER") != "none":
        print(BANNER, file=sys.stderr, flush=True)
    remote = " ".join(words)
    if mode == "echo":
        print(json.dumps(shlex.split(remote)))
        return 0
    code = subprocess.run(["bash", "-c", remote], check=False).returncode
    return 255 if code < 0 else code


def main():
    args = sys.argv[1:]
    record = os.environ.get("FAKE_SSH_RECORD")
    if record:
        with open(record, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(args) + "\n")
    return control(args) if "-O" in args else dial(args)


if __name__ == "__main__":
    sys.exit(main())
