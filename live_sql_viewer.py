"""Linux terminal inspector for a running map's authoritative gameplay SQLite connection."""
import argparse
import json
import math
import os
import select
import secrets
import sqlite3
import stat
import sys
import time
from pathlib import Path

REQUEST_BYTES = 4096
REPLY_BYTES = 96 * 1024
PAGE = 12
MAX_PAGE = 32


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}")
    return value


class LiveRows:
    """Only named, parameterized reads against tables declared by the running map."""
    def __init__(self, connection):
        self.db = connection
        self.tables = {}
        self.roles = {}
        for name, in connection.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*' ORDER BY name"
        ):
            cols = list(connection.execute(f"PRAGMA table_info({quote(name)})"))
            key = [col[1] for col in sorted(cols, key=lambda col: col[5]) if col[5]]
            if key:
                self.tables[name] = {"name": name, "key": key, "columns": [col[1] for col in cols]}
                self.roles[name] = []
        for child in self.tables:
            foreign = {}
            for fk in connection.execute(f"PRAGMA foreign_key_list({quote(child)})"):
                foreign.setdefault(fk[0], []).append(tuple(fk))
            for ident, parts in foreign.items():
                parts.sort(key=lambda fk: fk[1])
                parent = parts[0][2]
                if parent not in self.tables:
                    continue
                src = [fk[3] for fk in parts]
                dest = [fk[4] for fk in parts]
                if dest[0] is None:
                    dest = self.tables[parent]["key"]
                for source, target, direction in [(child,parent,"outgoing"),(parent,child,"incoming")]:
                    self.roles[source].append({"id": f"{child}/{ident}/{direction}",
                        "table": target, "direction": direction, "from":src, "to":dest})

    def page(self, table, offset, limit, columns=(), values=()):
        key = self.tables[table]["key"]
        fields = self.tables[table]["columns"]
        predicate = " AND ".join(quote(c) + " = ?" for c in columns)
        sql = "SELECT " + ", ".join(map(quote, fields)) + " FROM " + quote(table)
        if predicate:
            sql += " WHERE " + predicate
        sql += " ORDER BY " + ", ".join(map(quote, key)) + " LIMIT ? OFFSET ?"
        result = []
        more = False
        for item in self.db.execute(sql, [*values, limit + 1, offset]):
            if len(result) == limit:
                more = True
                break
            row = dict(zip(fields, item))
            result.append(self.describe(row, key))
        return {"table":table, "rows":result, "offset":offset, "more":more}

    @staticmethod
    def describe(row, key):
        display = {}
        for name, value in row.items():
            if isinstance(value, bytes):
                value = f"<{len(value)} bytes>"
            elif isinstance(value, str) and len(value) > 512:
                value = value[:512] + "…"
            display[name] = value
        return {"key": [row[name] for name in key], "values": display}

    def get(self, table, key):
        columns = self.tables[table]["key"]
        if not isinstance(key, list) or len(key) != len(columns) or any(type(v) not in (int, float, str) for v in key):
            raise ValueError("Supply the declared primary key as a JSON array")
        fields = self.tables[table]["columns"]
        where = " AND ".join(quote(c) + " = ?" for c in columns)
        row = self.db.execute("SELECT " + ", ".join(map(quote,fields)) + " FROM " + quote(table) + " WHERE " + where, key).fetchone()
        if row is None:
            raise ValueError("Row no longer exists in this running map")
        return dict(zip(fields, row))

    def peers(self, row, role, offset, limit):
        outgoing = role["direction"] == "outgoing"
        own, other = (role["from"], role["to"]) if outgoing else (role["to"], role["from"])
        return self.page(role["table"], offset, limit, other, [row[c] for c in own])

    def read(self, args):
        op = args["op"]
        if op == "tables":
            return list(self.tables.values())
        if op not in ("count", "rows", "row", "links", "peers"):
            raise ValueError("Choose tables, count, rows, row, links, or peers")
        table = args.get("table")
        if not isinstance(table,str) or table not in self.tables:
            raise ValueError("Unknown gameplay table")
        if op == "count":
            return {"count": self.db.execute("SELECT count(*) FROM " + quote(table)).fetchone()[0]}
        offset = integer(args.get("offset", 0), 0, 10_000_000, "offset")
        limit = integer(args.get("limit", PAGE), 1, MAX_PAGE, "limit")
        if op == "rows":
            return self.page(table, offset, limit)
        key = args.get("key")
        row = self.get(table,key)
        if op == "row":
            return self.describe(row, self.tables[table]["key"])
        roles = self.roles[table]
        if op == "peers":
            role = next((r for r in roles if r["id"] == args.get("relation")), None)
            if role is None:
                raise ValueError("Unknown relationship for this table")
            return self.peers(row, role, offset, limit)
        selected = roles[offset:offset+min(limit,8)]
        groups = []
        for role in selected:
            page = self.peers(row, role, 0, 2)
            groups.append({**role, "rows":page["rows"], "more":page["more"]})
        return {"groups": groups, "offset":offset, "more":offset+len(groups)<len(roles)}


class LiveSQLServer:
    """Private FIFO queue. Call poll() on the simulation thread between updates."""
    def __init__(self, connection, socket_path):
        self.socket_path = Path(socket_path)
        self.data = LiveRows(connection)
        self.directory = None
        self.inbox = None
        self.buffer = b""
        self.writers = {}

    def __enter__(self):
        # A new owner-only directory prevents accidental use of another process's endpoint.
        self.socket_path.mkdir(mode=0o700)
        try:
            self.directory = os.open(self.socket_path, os.O_DIRECTORY | os.O_NOFOLLOW)
            os.mkfifo("requests", mode=0o600, dir_fd=self.directory)
            self.inbox = os.open("requests", os.O_RDWR | os.O_NONBLOCK, dir_fd=self.directory)
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        for fd in self.writers:
            os.close(fd)
        self.writers.clear()
        if self.inbox is not None:
            os.close(self.inbox)
            self.inbox = None
        if self.directory is not None:
            try:
                os.unlink("requests", dir_fd=self.directory)
            except FileNotFoundError:
                pass
            for name in os.listdir(self.directory):
                token = name.removeprefix("reply-")
                if name == token or len(token) != 32 or any(ch not in "0123456789abcdef" for ch in token):
                    continue
                try:
                    entry = os.stat(name, dir_fd=self.directory, follow_symlinks=False)
                    if stat.S_ISFIFO(entry.st_mode):
                        os.unlink(name, dir_fd=self.directory)
                except FileNotFoundError:
                    pass
            original = os.fstat(self.directory)
            os.close(self.directory)
            self.directory = None
            try:
                current = self.socket_path.lstat()
                if (current.st_dev,current.st_ino) == (original.st_dev,original.st_ino):
                    self.socket_path.rmdir()
            except OSError:
                pass

    def __exit__(self, *exc):
        self.close()

    def answer(self, args):
        try:
            if self.data.db.in_transaction:
                raise ValueError("Gameplay update still in progress; refresh after it finishes")
            # This prototype owns this connection and installs no other progress handler.
            stop = time.monotonic() + .025
            self.data.db.set_progress_handler(lambda: int(time.monotonic() >= stop), 1000)
            try:
                result = self.data.read(args)
            finally:
                self.data.db.set_progress_handler(None, 0)
            packet = json.dumps({"result":result}, ensure_ascii=True, allow_nan=False).encode()
            if len(packet) > REPLY_BYTES:
                raise ValueError("Result exceeds display budget; use a smaller page")
        except (sqlite3.Error, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            packet = json.dumps({"error":str(exc)[:512]}).encode()
        return packet + b"\n"

    def flush(self, fd):
        remaining, deadline = self.writers[fd]
        if time.monotonic() < deadline:
            try:
                size = os.write(fd, remaining)
                if size < len(remaining):
                    self.writers[fd] = remaining[size:], deadline
                    return
            except BlockingIOError:
                return
            except OSError:
                pass
        del self.writers[fd]
        os.close(fd)

    def poll(self):
        """One bounded read operation per poll, with nonblocking local pipe I/O."""
        for fd in tuple(self.writers):
            self.flush(fd)
        if b"\n" not in self.buffer:
            try:
                piece = os.read(self.inbox, REQUEST_BYTES)
            except BlockingIOError:
                return 0
            self.buffer += piece
            if b"\n" not in self.buffer:
                if len(self.buffer) >= REQUEST_BYTES:
                    self.buffer = b""
                return 0
        line, self.buffer = self.buffer.split(b"\n",1)
        token, _, payload = line.partition(b" ")
        if len(token) != 32 or any(ch not in b"0123456789abcdef" for ch in token):
            return 0
        try:
            fd = os.open("reply-" + token.decode(), os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW,
                         dir_fd=self.directory)
        except OSError:
            return 0
        if not stat.S_ISFIFO(os.fstat(fd).st_mode) or len(self.writers) >= 8:
            os.close(fd)
            return 0
        try:
            args = json.loads(payload)
            if not isinstance(args,dict):
                raise ValueError("Expected a request object")
            reply = self.answer(args)
        except (ValueError, RecursionError):
            reply = b'{"error":"Invalid viewer request"}\n'
        self.writers[fd] = memoryview(reply), time.monotonic()+5
        self.flush(fd)
        return 1


def request(socket_path, op, **args):
    """Read current rows via one request in the runner's private local FIFO directory."""
    path = Path(socket_path)
    token = secrets.token_hex(16)
    frame = token.encode() + b" " + json.dumps({"op":op, **args},allow_nan=False).encode() + b"\n"
    if len(frame) > REQUEST_BYTES:
        raise ValueError("Request exceeds 4 KiB limit")
    directory = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    reply_name = "reply-" + token
    reader = None
    created = False
    try:
        st = os.fstat(directory)
        if st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ValueError("Endpoint must be an owner-only directory")
        os.mkfifo(reply_name, mode=0o600, dir_fd=directory)
        created = True
        reader = os.open(reply_name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        writer = os.open("requests", os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        try:
            if not stat.S_ISFIFO(os.fstat(writer).st_mode):
                raise ValueError("Invalid request pipe")
            if os.write(writer, frame) != len(frame):
                raise OSError("Incomplete request")
        finally:
            os.close(writer)
        data = bytearray()
        deadline = time.monotonic()+15
        while not data.endswith(b"\n"):
            wait = deadline - time.monotonic()
            if wait <= 0 or not select.select([reader], [], [], wait)[0]:
                raise TimeoutError("No reply within 15 seconds; check that the simulation is advancing")
            piece = os.read(reader, 16384)
            if not piece:
                raise ConnectionError("Viewer disconnected during read")
            data.extend(piece)
            if len(data) > REPLY_BYTES+1:
                raise ValueError("Reply exceeds display budget")
        reply = json.loads(data)
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["result"]
    finally:
        if reader is not None:
            os.close(reader)
        if created:
            try:
                os.unlink(reply_name, dir_fd=directory)
            except FileNotFoundError:
                pass
        os.close(directory)


def browse(path):
    """A small navigable terminal view. History stores keys; every screen refetches rows."""
    trail = [{"op":"tables"}]
    print("Running map · live gameplay SQLite · read only\nPress Enter to refresh, b to go back, q to quit.")
    while trail:
        args = trail[-1]
        choices = []
        nxt = None
        def choice(label, target):
            choices.append(target)
            print(f"  {len(choices):>2}. {label}")
        op = args["op"]
        print()
        try:
            data = request(path, **args)
            if op == "tables":
                print("Gameplay tables")
                for table in data:
                    choice(table["name"], {"op":"rows","table":table["name"]})
            elif op in ("rows","peers"):
                print(f"{data['table']} · rows from {data['offset'] + 1}")
                for row in data["rows"]:
                    preview = json.dumps(row["values"],ensure_ascii=True)
                    choice(preview[:185], {"op":"row","table":data["table"],"key":row["key"]})
                if data["more"]:
                    nxt = {**args, "offset":data["offset"] + len(data["rows"])}
            elif op == "row":
                print(f"{args['table']} {json.dumps(data['key'])}")
                for column, value in data["values"].items():
                    print(f"  {column} = {json.dumps(value)}")
                choice("Follow declared relationships", {**args,"op":"links"})
            else:
                print(f"{args['table']} {json.dumps(args['key'])} · one-hop relationships")
                for group in data["groups"]:
                    arrow = "→" if group["direction"] == "outgoing" else "←"
                    role = ", ".join(group["from"]) + " → " + ", ".join(group["to"])
                    print(f"  {arrow} {group['table']} ({role})")
                    if not group["rows"]:
                        print("     No matching row at this read")
                    for row in group["rows"]:
                        choice("   " + json.dumps(row["key"]),
                               {"op":"row","table":group["table"],"key":row["key"]})
                    if group["more"]:
                        choice("   Browse all matches", {**args, "offset":0, "op":"peers",
                                                       "relation":group["id"]})
                if data["more"]:
                    nxt = {**args,"offset":data["offset"] + len(data["groups"])}
        except (ValueError,OSError) as exc:
            print(f"Read failed: {exc}")
        try:
            selection = input("Row number / Enter / b / q" + (" / n (next)" if nxt else "") + "> ").strip()
        except EOFError:
            break
        if selection == "q":
            break
        if selection == "b":
            trail.pop()
        elif selection == "n" and nxt:
            trail.append(nxt)
        elif selection.isascii() and selection.isdecimal() and len(selection) < 6 and 1 <= int(selection) <= len(choices):
            trail.append(choices[int(selection)-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True, type=Path, metavar="ENDPOINT",
                        help="private local FIFO directory printed by the running simulation")
    commands = parser.add_subparsers(dest="op")
    commands.add_parser("tables", help="list gameplay tables and keys")
    for op in ("count", "rows", "row", "links", "peers", "watch"):
        cmd = commands.add_parser(op)
        cmd.add_argument("table")
        if op in ("row","links","peers"):
            cmd.add_argument("key", type=json.loads, help='primary key as JSON array, e.g. [1]')
        if op == "peers":
            cmd.add_argument("relation", help="relationship ID returned by links")
        if op not in ("row", "count"):
            cmd.add_argument("--offset", type=int, default=0)
            cmd.add_argument("--limit", type=int, default=PAGE)
        if op == "watch":
            cmd.add_argument("--interval", type=float, default=1.0, help="wall seconds between reads (minimum .1)")
            cmd.add_argument("--samples", type=int, default=5)
    args = vars(parser.parse_args())
    op = args.pop("op")
    path = args.pop("socket")
    try:
        if op is None:
            browse(path)
        elif op == "watch":
            interval, samples = args.pop("interval"), args.pop("samples")
            if not math.isfinite(interval) or not .1 <= interval <= 3600 or not 1 <= samples <= 10000:
                raise ValueError("Use interval .1–3600 seconds and 1–10000 samples")
            for i in range(samples):
                result = request(path,"rows",**args)
                print(json.dumps({"read_at_unix":time.time(),"page":result}), flush=True)
                if i+1 < samples:
                    time.sleep(interval)
        else:
            print(json.dumps(request(path, op, **args), indent=2))
    except (ValueError,OSError) as exc:
        parser.exit(1, f"Live viewer: {exc}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
