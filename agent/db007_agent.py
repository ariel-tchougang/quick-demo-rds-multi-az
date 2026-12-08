#!/usr/bin/env python3
"""DB007 agent - RDS Multi-AZ failover demo (RDS for PostgreSQL).

  db007 status    where are the primary and the standby(s)?
  db007 run       continuous writes, live failover detection, mission report on Ctrl+C
                  (--load: heavy background writes, so the failover has work to recover)
  db007 failover  triggers the failover (same as the console button)
  db007 events    RDS events of the last hour: AWS's official timeline
  db007 lag       how long until a committed write is readable on each reader? (02, 03)

Configuration: environment variables written at first boot in /opt/db007/agent.env.
The database password is never stored on disk: it is read from the secret that RDS
manages in Secrets Manager (ManageMasterUserPassword), with the instance role.
"""
import argparse
import ipaddress
import json
import os
import socket
import statistics
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import boto3
import psycopg

MODE = os.environ.get("DB007_MODE", "instance")          # instance | cluster | aurora
IS_CLUSTER = MODE in ("cluster", "aurora")              # same RDS APIs for both kinds of cluster
REGION = os.environ.get("DB007_REGION", "")
RESOURCE_ID = os.environ.get("DB007_RESOURCE_ID", "")    # DB instance id or DB cluster id
ENDPOINT = os.environ.get("DB007_ENDPOINT", "")          # instance endpoint or cluster writer endpoint
PORT = int(os.environ.get("DB007_PORT", "5432"))
DBNAME = os.environ.get("DB007_DBNAME", "datacorp")
SECRET_ARN = os.environ.get("DB007_SECRET_ARN", "")
# "10.0.11.0/24=eu-west-1a,10.0.12.0/24=eu-west-1b": turns a database IP into its AZ, live
SUBNET_AZS = os.environ.get("DB007_SUBNET_AZS", "")

WRITE_INTERVAL_S = 0.2      # 5 writes per second when the database is up
RETRY_INTERVAL_S = 0.5      # fixed retry interval when it's down: a precise RTO measure
# A write with no answer after this delay is abandoned (counted "in doubt"). Without it, a COMMIT
# stuck on the old writer during a failover (a synchronous commit waiting for a standby that is
# being promoted) holds the agent until that server closes the connection: 90 s seen on version 02,
# while the DNS had switched after 16 s. statement_timeout does not cover the wait at COMMIT.
WRITE_DEADLINE_S = 3.0

LABEL = {
    "instance": "Multi-AZ DB instance (1 primary + 1 standby, not readable)",
    "cluster": "Multi-AZ DB cluster (1 writer + 2 readable standbys)",
    "aurora": "Aurora PostgreSQL cluster (1 writer + 1 reader, shared storage over 3 AZs)",
}

if sys.stdout.isatty() and not os.environ.get("NO_COLOR"):
    RED, GREEN, YELLOW, BLUE, CYAN, BOLD, RESET = (
        "\033[31m", "\033[32m", "\033[33m", "\033[34m", "\033[36m", "\033[1m", "\033[0m")
else:
    RED = GREEN = YELLOW = BLUE = CYAN = BOLD = RESET = ""


def now_str():
    return datetime.now().strftime("%H:%M:%S")


def say(color, tag, text):
    print(f"{now_str()} {color}{tag:<6}{RESET} {text}", flush=True)


# --- Where is this IP? ---------------------------------------------------------
NETWORKS = []
for item in filter(None, SUBNET_AZS.split(",")):
    cidr, az = item.split("=")
    NETWORKS.append((ipaddress.ip_network(cidr.strip()), az.strip()))


def az_of(ip):
    if not ip:
        return "?"
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "?"
    for network, az in NETWORKS:
        if address in network:
            return az
    return "?"


def where(ip):
    return f"{ip} ({az_of(ip)})" if ip else "unresolved"


def resolve(host):
    try:
        return socket.getaddrinfo(host, PORT, proto=socket.IPPROTO_TCP)[0][4][0]
    except OSError:
        return None


# --- AWS ------------------------------------------------------------------------
def rds():
    return boto3.client("rds", region_name=REGION)


_creds = {}


def credentials(refresh=False):
    if refresh or not _creds:
        secret = boto3.client("secretsmanager", region_name=REGION).get_secret_value(SecretId=SECRET_ARN)
        _creds.update(json.loads(secret["SecretString"]))
    return _creds["username"], _creds["password"]


def connect(host=None):
    user, password = credentials()
    # Short timeouts everywhere: a dead primary must surface as an error within ~2 s,
    # not as a connection stuck until the TCP timeout.
    return psycopg.connect(
        host=host or ENDPOINT, port=PORT, dbname=DBNAME, user=user, password=password,
        sslmode="require", connect_timeout=2, application_name="db007-agent",
        keepalives=1, keepalives_idle=1, keepalives_interval=1, keepalives_count=2,
        tcp_user_timeout=2000, options="-c statement_timeout=2000",
        autocommit=True,
    )


# --- db007 status -----------------------------------------------------------------
def topology():
    """Returns (status, [(role, instance id, AZ)])."""
    client = rds()
    if IS_CLUSTER:
        cluster = client.describe_db_clusters(DBClusterIdentifier=RESOURCE_ID)["DBClusters"][0]
        writers = {m["DBInstanceIdentifier"]: m["IsClusterWriter"] for m in cluster["DBClusterMembers"]}
        instances = client.describe_db_instances(
            Filters=[{"Name": "db-cluster-id", "Values": [RESOURCE_ID]}])["DBInstances"]
        rows = sorted(((("WRITER" if writers.get(i["DBInstanceIdentifier"]) else "reader"),
                        i["DBInstanceIdentifier"], i.get("AvailabilityZone", "?")) for i in instances),
                      key=lambda r: r[0] != "WRITER")
        return cluster["Status"], rows
    instance = client.describe_db_instances(DBInstanceIdentifier=RESOURCE_ID)["DBInstances"][0]
    rows = [("PRIMARY", RESOURCE_ID, instance.get("AvailabilityZone", "?"))]
    if instance.get("SecondaryAvailabilityZone"):
        rows.append(("standby", "(hidden: not readable, no endpoint)", instance["SecondaryAvailabilityZone"]))
    return instance["DBInstanceStatus"], rows


def cmd_status(_args):
    status, rows = topology()
    print(f"{BOLD}{LABEL[MODE]}{RESET}")
    print(f"  Resource : {RESOURCE_ID} ({status})")
    for role, name, az in rows:
        color = GREEN if role in ("PRIMARY", "WRITER") else CYAN
        print(f"  {color}{role:<8}{RESET} {az:<14} {name}")
    print(f"  Endpoint : {ENDPOINT}")
    print(f"             -> resolves to {where(resolve(ENDPOINT))}")


# --- db007 failover / events --------------------------------------------------------
def cmd_failover(_args):
    if IS_CLUSTER:
        rds().failover_db_cluster(DBClusterIdentifier=RESOURCE_ID)
        say(RED, "FAIL!", f"Failover of the DB cluster {RESOURCE_ID} requested")
    else:
        rds().reboot_db_instance(DBInstanceIdentifier=RESOURCE_ID, ForceFailover=True)
        say(RED, "FAIL!", f"Reboot with failover of {RESOURCE_ID} requested")


def cmd_events(_args):
    client = rds()
    sources = [(RESOURCE_ID, "db-cluster" if IS_CLUSTER else "db-instance")]
    if IS_CLUSTER:
        _, rows = topology()
        sources += [(name, "db-instance") for _, name, _ in rows]
    events = []
    for identifier, source_type in sources:
        events += client.describe_events(SourceIdentifier=identifier, SourceType=source_type,
                                         Duration=60)["Events"]
    for event in sorted(events, key=lambda e: e["Date"]):
        local = event["Date"].astimezone().strftime("%H:%M:%S")
        print(f"{local}  {event['SourceIdentifier']:<36} {event['Message']}")
    if not events:
        print("No event in the last hour.")


# --- db007 run ------------------------------------------------------------------------
class Mission:
    def __init__(self):
        self.run_id = str(uuid.uuid4())
        self.seq = 0
        self.acked = set()          # COMMIT acknowledged to the client: must survive (RPO = 0)
        self.in_doubt = set()       # sent, but no acknowledgement: outcome unknown
        self.first_ip = None
        self.last_ip = None
        self.down_since = None
        self.last_error = ""
        self.outages = []           # (duration, primary before, primary after)
        self.dns_ip = None
        self.dns_changes = []       # (seconds since the outage started, old ip, new ip)
        self.stop = threading.Event()


def ensure_schema():
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS db007_events (
              run_id     uuid        NOT NULL,
              seq        bigint      NOT NULL,
              written_at timestamptz NOT NULL DEFAULT now(),
              writer_ip  inet        DEFAULT inet_server_addr(),
              PRIMARY KEY (run_id, seq))""")


def cut_connection(conn, fired):
    """Watchdog: shuts the TCP socket under a write that hangs, so the client gives up.
    Not a cancel request on purpose: cancelling a COMMIT that waits for a standby makes
    PostgreSQL return success for a transaction that may not be replicated."""
    fired.set()
    try:
        with socket.socket(fileno=os.dup(conn.fileno())) as sock:
            sock.shutdown(socket.SHUT_RDWR)
    except Exception:
        pass


def write_once(mission):
    """One INSERT on a fresh connection (fresh DNS lookup too). Returns the writer IP or None."""
    mission.seq += 1
    seq, sent = mission.seq, False
    fired = threading.Event()
    try:
        conn = connect()
        watchdog = threading.Timer(WRITE_DEADLINE_S, cut_connection, args=(conn, fired))
        watchdog.daemon = True
        try:
            sent = True
            watchdog.start()
            row = conn.execute(
                "INSERT INTO db007_events (run_id, seq) VALUES (%s, %s) RETURNING host(writer_ip)",
                (mission.run_id, seq)).fetchone()
        finally:
            watchdog.cancel()
            try:
                conn.close()
            except Exception:
                pass
        mission.acked.add(seq)
        return row[0]
    except Exception as exc:
        if sent:
            mission.in_doubt.add(seq)
        message = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        if fired.is_set():
            message = f"no answer after {WRITE_DEADLINE_S:.0f}s, connection abandoned (stuck on the old writer?)"
        elif "password authentication failed" in message:
            credentials(refresh=True)       # the managed secret was rotated
        mission.last_error = message[:90]
        return None


# --- db007 run --load: background write load ---------------------------------------------
# On a small idle database, the three versions fail over in about the same time: there is
# nothing to recover. AWS's figures assume a real workload. These workers write heavily, on
# their own connections, so the failover has dirty pages and WAL to deal with.
LOAD_BATCH_ROWS = 2000      # one transaction: 2000 rows of 1 KB, about 2 MB of data (and of WAL)
LOAD_KEEP_ROWS = 100_000    # the ballast table is capped at about 100 MB


class Load:
    def __init__(self, workers):
        self.workers = workers
        self.bytes = 0
        self.errors = 0
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self._last = (self.started, 0)

    def add(self, nbytes):
        with self.lock:
            self.bytes += nbytes

    def rate(self):
        """MB/s since the previous call."""
        now, nbytes = time.monotonic(), self.bytes
        (then, before), self._last = self._last, (now, nbytes)
        return (nbytes - before) / max(now - then, 0.001) / 1e6


def load_connect():
    user, password = credentials()
    return psycopg.connect(
        host=ENDPOINT, port=PORT, dbname=DBNAME, user=user, password=password,
        sslmode="require", connect_timeout=2, application_name="db007-load",
        keepalives=1, keepalives_idle=1, keepalives_interval=1, keepalives_count=2,
        tcp_user_timeout=5000, options="-c statement_timeout=30000", autocommit=True,
    )


def load_worker(mission, load, number):
    batches = 0
    while not mission.stop.is_set():
        try:
            with load_connect() as conn:
                while not mission.stop.is_set():
                    conn.execute("INSERT INTO db007_ballast (pad) SELECT repeat(md5(random()::text), 32)"
                                 " FROM generate_series(1, %s)", (LOAD_BATCH_ROWS,))
                    load.add(LOAD_BATCH_ROWS * 1024)
                    batches += 1
                    if number == 0 and batches % 25 == 0:      # one worker keeps the table small
                        conn.execute("DELETE FROM db007_ballast"
                                     " WHERE id < (SELECT max(id) FROM db007_ballast) - %s", (LOAD_KEEP_ROWS,))
        except Exception:
            with load.lock:
                load.errors += 1
            mission.stop.wait(1)        # the database is failing over: retry quietly


def start_load(mission, workers):
    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS db007_ballast (id bigserial PRIMARY KEY, pad text NOT NULL)")
        conn.execute("TRUNCATE db007_ballast")
    load = Load(workers)
    for number in range(workers):
        threading.Thread(target=load_worker, args=(mission, load, number), daemon=True).start()
    print(f"Load: {workers} workers, transactions of ~{LOAD_BATCH_ROWS * 1024 // 1_000_000} MB"
          f" in table db007_ballast (capped at ~{LOAD_KEEP_ROWS * 1024 // 1_000_000} MB)."
          " Let it run 2 minutes before the failover.")
    return load


def watch_dns(mission):
    while not mission.stop.is_set():
        ip = resolve(ENDPOINT)
        if ip and ip != mission.dns_ip:
            if mission.dns_ip is not None:
                since = f" (+{time.monotonic() - mission.down_since:.1f}s into the outage)" if mission.down_since else ""
                mission.dns_changes.append((mission.dns_ip, ip))
                say(BLUE, "DNS", f"{ENDPOINT.split('.')[0]}... now -> {where(ip)}, was {where(mission.dns_ip)}{since}")
            mission.dns_ip = ip
        mission.stop.wait(1)


def cmd_run(args):
    print(f"{BOLD}=== MISSION DB007 ==={RESET}")
    try:
        cmd_status(args)
    except Exception as exc:                # the demo works even without the describe permissions
        print(f"  (topology unavailable: {exc})")
    ensure_schema()
    mission = Mission()
    mission.dns_ip = resolve(ENDPOINT)
    threading.Thread(target=watch_dns, args=(mission,), daemon=True).start()
    load = start_load(mission, args.load) if args.load else None
    print(f"\nWriting 5 rows per second. Trigger the failover from the console (or: db007 failover).")
    print("Ctrl+C for the mission report.\n")

    deadline = time.monotonic() + args.duration if args.duration else None
    last_print = 0.0
    try:
        while not (deadline and time.monotonic() > deadline):
            started = time.monotonic()
            ip = write_once(mission)
            now = time.monotonic()
            if ip:
                mission.first_ip = mission.first_ip or ip
                if mission.down_since is not None:
                    outage = now - mission.down_since
                    mission.outages.append((outage, mission.last_ip, ip))
                    moved = f"{RED}{BOLD}new primary{RESET} {where(ip)}, was {where(mission.last_ip)}" \
                        if ip != mission.last_ip else f"same primary {where(ip)}"
                    say(GREEN, "BACK", f"{BOLD}writes resumed after {outage:.1f}s{RESET} - {moved}")
                    mission.down_since = None
                    last_print = now
                mission.last_ip = ip
                if now - last_print >= 1:
                    extra = f"   load {load.rate():5.1f} MB/s" if load else ""
                    say(GREEN, "UP", f"{len(mission.acked):>6} writes acknowledged   primary {where(ip)}{extra}")
                    last_print = now
                time.sleep(max(0.0, WRITE_INTERVAL_S - (time.monotonic() - started)))
            else:
                if mission.down_since is None:
                    mission.down_since = started
                    say(RED, "DOWN", f"{BOLD}write failed{RESET} - {mission.last_error}")
                    last_print = now
                elif now - last_print >= 1:
                    say(YELLOW, "DOWN", f"{now - mission.down_since:5.1f}s  {mission.last_error}")
                    last_print = now
                time.sleep(max(0.0, RETRY_INTERVAL_S - (time.monotonic() - started)))
    except KeyboardInterrupt:
        print()
    mission.stop.set()
    report(mission, load)


def report(mission, load=None):
    print(f"\n{BOLD}==================== DB007 MISSION REPORT ===================={RESET}")
    print(f"Deployment            : {LABEL[MODE]}")
    if load:
        elapsed = time.monotonic() - load.started
        print(f"Background load       : {load.workers} workers, {load.bytes / 1e6:.0f} MB written"
              f" ({load.bytes / 1e6 / max(elapsed, 0.001):.1f} MB/s on average), {load.errors} reconnections")
    if mission.down_since is not None:
        print(f"{YELLOW}The database is still down: waiting for it to verify the data (up to 2 min)...{RESET}")
    found, error = None, ""
    deadline = time.monotonic() + 120
    while found is None and time.monotonic() < deadline:
        try:
            with connect() as conn:
                found = {r[0] for r in conn.execute(
                    "SELECT seq FROM db007_events WHERE run_id = %s", (mission.run_id,)).fetchall()}
        except Exception as exc:
            error = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
            time.sleep(2)

    print(f"Primary at start      : {where(mission.first_ip)}")
    print(f"Primary at the end    : {where(mission.last_ip)}")
    for i, (duration, before, after) in enumerate(mission.outages, 1):
        change = "primary changed" if before != after else "same primary"
        label = f"Outage #{i} (RTO)"
        print(f"{label:<22}: {BOLD}{duration:.1f} s{RESET} (first failed write -> first acknowledged write, {change})")
    if not mission.outages:
        print("Outage                : none observed")
    for old, new in mission.dns_changes:
        print(f"Endpoint DNS          : {where(old)} -> {where(new)} (same name, new IP)")
    if found is None:
        print(f"{RED}Data check            : impossible, database unreachable ({error}){RESET}")
        return
    lost = mission.acked - found
    print(f"Acknowledged writes   : {len(mission.acked)}, found in the database: {len(mission.acked) - len(lost)}")
    if lost:
        print(f"{RED}{BOLD}RPO                   : {len(lost)} ACKNOWLEDGED WRITES LOST{RESET}")
    else:
        print(f"{GREEN}{BOLD}RPO                   : 0 - every acknowledged write survived{RESET}")
    if mission.in_doubt:
        committed = len(mission.in_doubt & found)
        print(f"Writes in doubt       : {len(mission.in_doubt)} (sent during the failure, never acknowledged:"
              f" {committed} committed, {len(mission.in_doubt) - committed} not)")
        print("                        -> not data loss: the application never got a confirmation")
    print(f"{BOLD}=============================================================={RESET}")
    print("Mission accomplished. License to query remains valid.")


# --- db007 lag -------------------------------------------------------------------------
# One single clock, the agent's: no comparison between the clocks of two servers.
#   1. INSERT on the writer; t_ack = the moment the COMMIT acknowledgement comes back.
#   2. Right away, each reader is polled in a tight loop on a persistent connection,
#      through ITS OWN instance endpoint (the reader endpoint would pick one at random).
#   3. Visibility = the middle of the first query that sees the row (that compensates
#      for the network round trip). Resolution: about one round trip, ~1 ms in a Region.
# The very first poll is also the "immediate read" of a client that reads right after
# writing: when it misses the row, that's a stale read.
LAG_TIMEOUT_S = 5.0
LAG_METRIC = {"cluster": "ReplicaLag", "aurora": "AuroraReplicaLag"}


def readers():
    """[(short name, instance endpoint, AZ)] of the reader instances of the cluster."""
    client = rds()
    cluster = client.describe_db_clusters(DBClusterIdentifier=RESOURCE_ID)["DBClusters"][0]
    writers = {m["DBInstanceIdentifier"]: m["IsClusterWriter"] for m in cluster["DBClusterMembers"]}
    result = []
    for i in client.describe_db_instances(
            Filters=[{"Name": "db-cluster-id", "Values": [RESOURCE_ID]}])["DBInstances"]:
        name = i["DBInstanceIdentifier"]
        if writers.get(name) or not i.get("Endpoint"):
            continue
        short = name[len(RESOURCE_ID) + 1:] if name.startswith(RESOURCE_ID + "-") else name
        result.append((short, i["Endpoint"]["Address"], i.get("AvailabilityZone", "?")))
    return sorted(result)


def wait_for_table(conn, timeout_s=30):
    """The table is created on the writer: wait until the reader has replayed the DDL."""
    deadline = time.monotonic() + timeout_s
    while conn.execute("SELECT to_regclass('public.db007_lag')").fetchone()[0] is None:
        if time.monotonic() > deadline:
            raise TimeoutError("the table db007_lag never showed up on this reader")
        time.sleep(0.2)


def poll_until_visible(conn, run_id, seq, t_ack):
    """Returns (lag in ms or None on timeout, True if the immediate read was stale)."""
    stale = None
    while True:
        t_send = time.perf_counter()        # high-resolution clock: milliseconds matter here
        row = conn.execute("SELECT 1 FROM db007_lag WHERE run_id = %s AND seq = %s",
                           (run_id, seq)).fetchone()
        t_recv = time.perf_counter()
        if stale is None:
            stale = row is None
        if row:
            return max(0.0, (t_send + t_recv) / 2 - t_ack) * 1000, stale
        if t_recv - t_ack > LAG_TIMEOUT_S:
            return None, stale


def percentile(values, pct):
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, round(pct / 100 * len(ordered)) - 1))]


def cmd_lag(args):
    print(f"{BOLD}=== MISSION DB007 - READ AFTER WRITE ==={RESET}")
    if not IS_CLUSTER:
        print(f"{LABEL[MODE]}:")
        print("  the standby is NOT readable (no endpoint): there is no replica to read from, so")
        print("  nothing to measure. That's precisely the difference with versions 02 and 03.")
        print("  To scale reads here, you would add a read replica: asynchronous, RPO > 0.")
        return

    run_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS db007_lag (
              run_id     uuid        NOT NULL,
              seq        bigint      NOT NULL,
              written_at timestamptz NOT NULL DEFAULT clock_timestamp(),
              PRIMARY KEY (run_id, seq))""")
    targets = readers()
    if not targets:
        print("No reader instance found (a failover in progress?). Try again in a few seconds.")
        return
    print(LABEL[MODE])
    for short, _, az in targets:
        print(f"  reader {short:<12} {az}")
    print(f"\nOne write per {args.interval:g} s on the writer; each reader is then polled until the row shows up.")
    print("Ctrl+C for the summary.\n")

    results = {short: [] for short, _, _ in targets}     # [(lag ms or None, stale)]
    writer = connect()
    conns = {}
    for short, host, _ in targets:
        conns[short] = connect(host)
        wait_for_table(conns[short])
    pool = ThreadPoolExecutor(max_workers=4)
    seq = 0
    try:
        while not (args.samples and seq >= args.samples):
            started = time.monotonic()
            if writer is None:                  # after an error (a failover, for instance)
                try:
                    targets = readers() or targets
                    writer = connect()
                    conns = {short: connect(host) for short, host, _ in targets}
                    for short, _, _ in targets:
                        results.setdefault(short, [])
                    say(GREEN, "OK", "reconnected to the writer and to " +
                        ", ".join(f"{s} ({az})" for s, _, az in targets))
                except Exception as exc:
                    writer = None
                    say(YELLOW, "WARN", f"still unreachable: {str(exc).strip()[:80]}")
                    time.sleep(2)
                    continue
            seq += 1
            try:
                writer.execute("INSERT INTO db007_lag (run_id, seq) VALUES (%s, %s)", (run_id, seq))
                t_ack = time.perf_counter()
                futures = {short: pool.submit(poll_until_visible, conns[short], run_id, seq, t_ack)
                           for short in conns}
                parts = []
                for short, _, az in targets:
                    lag_ms, stale = futures[short].result()
                    results[short].append((lag_ms, stale))
                    shown = f"{lag_ms:6.1f} ms" if lag_ms is not None else f"> {LAG_TIMEOUT_S:.0f} s "
                    mark = f" {YELLOW}(immediate read: stale){RESET}" if stale else ""
                    parts.append(f"{short} ({az}) {BOLD}{shown}{RESET}{mark}")
                say(CYAN, "LAG", f"#{seq:<4} " + "   ".join(parts))
            except Exception as exc:
                message = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
                say(YELLOW, "WARN", f"{message[:90]} - reconnecting")
                for c in [writer, *conns.values()]:
                    try:
                        c.close()
                    except Exception:
                        pass
                writer, conns = None, {}
                time.sleep(2)
                continue
            time.sleep(max(0.0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        print()
    pool.shutdown(wait=False)
    lag_report(results, targets)


def lag_report(results, targets):
    zones = {short: az for short, _, az in targets}
    print(f"\n{BOLD}================ DB007 READ-AFTER-WRITE REPORT ================{RESET}")
    print(f"Deployment : {LABEL[MODE]}")
    for short, samples in results.items():
        lags = [lag for lag, _ in samples if lag is not None]
        if not samples:
            continue
        stale = sum(1 for _, s in samples if s)
        timeouts = len(samples) - len(lags)
        line = f"reader {short} ({zones.get(short, '?')}): {len(samples)} writes"
        if lags:
            line += (f"   median {statistics.median(lags):.1f} ms   p95 {percentile(lags, 95):.1f} ms"
                     f"   max {max(lags):.1f} ms")
        if timeouts:
            line += f"   {RED}{timeouts} not visible after {LAG_TIMEOUT_S:.0f} s{RESET}"
        print(line)
        print(f"           immediate reads that missed the write: {stale}/{len(samples)}"
              f" ({100 * stale / len(samples):.0f}%)")
    print("Lesson     : durable is not readable. The COMMIT returned (durable), the readers showed")
    print("             the row a few milliseconds later. To read your own writes: the writer endpoint.")
    print(f"Compare    : RDS console > the reader instance > Monitoring > {LAG_METRIC.get(MODE, 'ReplicaLag')}")
    print(f"{BOLD}=============================================================={RESET}")


def main():
    parser = argparse.ArgumentParser(prog="db007", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="where are the primary and the standby(s)?").set_defaults(func=cmd_status)
    run = sub.add_parser("run", help="continuous writes until Ctrl+C, then the mission report")
    run.add_argument("--duration", type=int, default=0, help="stop after N seconds (default: Ctrl+C)")
    run.add_argument("--load", type=int, nargs="?", const=2, default=0, metavar="WORKERS",
                     help="heavy background writes, so the failover has work to recover (default: 2 workers)")
    run.set_defaults(func=cmd_run)
    sub.add_parser("failover", help="trigger the failover").set_defaults(func=cmd_failover)
    sub.add_parser("events", help="RDS events of the last hour").set_defaults(func=cmd_events)
    lag = sub.add_parser("lag", help="time until a committed write is readable on each reader")
    lag.add_argument("--interval", type=float, default=1.0, help="seconds between two writes (default 1)")
    lag.add_argument("--samples", type=int, default=0, help="stop after N writes (default: Ctrl+C)")
    lag.set_defaults(func=cmd_lag)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
