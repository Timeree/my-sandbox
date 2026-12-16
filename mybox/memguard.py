import os
import signal
import sys
import time

INTERVAL = 12
KILL_FRACTION = 0.20
PROTECTED = ("opencode", "code-buddy", "codebuddy")


def cgroup_usage():
    """Return (used, total) from cgroup v2, minus reclaimable file cache."""
    base = "/sys/fs/cgroup"
    try:
        used = int(open(f"{base}/memory.current").read())
        raw = open(f"{base}/memory.max").read().strip()
        total = int(raw) if raw.isdigit() else 0
    except (OSError, ValueError):
        return 0, 0
    if not total:
        return 0, 0
    try:
        with open(f"{base}/memory.stat") as f:
            for line in f:
                if line.startswith("inactive_file "):
                    used -= int(line.split()[1])
                    break
    except (OSError, ValueError):
        pass
    return max(used, 0), total


def meminfo_usage():
    info = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, rest = line.partition(":")
                info[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError):
        return 0, 0
    total = info.get("MemTotal", 0)
    avail = info.get("MemAvailable", info.get("MemFree", 0))
    return max(total - avail, 0), total


def usage():
    used, total = cgroup_usage()
    return (used, total) if total else meminfo_usage()


def _protected_name(text):
    return os.path.basename(text).lower().startswith(PROTECTED)


def is_protected(pid):
    """True for opencode/codebuddy binaries, daemons and their shells."""
    try:
        if open(f"/proc/{pid}/comm").read().strip().lower().startswith(PROTECTED):
            return True
    except OSError:
        pass
    try:
        if _protected_name(os.readlink(f"/proc/{pid}/exe")):
            return True
    except OSError:
        pass
    try:
        raw = open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return False
    args = raw.split(b"\0")
    if args and _protected_name(args[0].decode(errors="replace")):
        return True
    # codebuddy 服务是 node 进程，进程名看不出来，只能看命令行里的路径
    return b"codebuddy" in raw.lower() or b"code-buddy" in raw.lower()


def candidates(skip):
    """Killable pids with VmRSS>0, largest first, skipping protected ones."""
    out = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        if pid <= 1 or pid in skip or is_protected(pid):
            continue
        try:
            with open(f"/proc/{pid}/status") as f:
                rss = 0
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss = int(line.split()[1]) * 1024
                        break
        except (OSError, ValueError):
            continue
        if rss > 0:
            out.append((pid, rss))
    out.sort(key=lambda item: item[1], reverse=True)
    return out


def cmdline(pid):
    try:
        raw = open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return "?"
    return raw.replace(b"\0", b" ").decode(errors="replace").strip() or "?"


def check_once(limit, skip):
    used, total = usage()
    if not total:
        return
    ratio = used / total
    if ratio < limit:
        return
    target = int(total * KILL_FRACTION)
    freed = 0
    killed = 0
    for pid, rss in candidates(skip):
        if freed >= target:
            break
        desc = cmdline(pid)
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError as exc:
            print(f"mybox memguard: cannot kill pid {pid}: {exc}", file=sys.stderr, flush=True)
            continue
        freed += rss
        killed += 1
        print(f"mybox memguard: mem {ratio:.0%} >= {limit:.0%}, "
              f"killed pid {pid} (rss {rss >> 20} MiB) {desc}", file=sys.stderr, flush=True)
    if killed:
        print(f"mybox memguard: freed ~{freed >> 20} MiB across {killed} process(es), "
              f"target {target >> 20} MiB ({KILL_FRACTION:.0%})", file=sys.stderr, flush=True)


def run(limit):
    skip = {os.getpid(), os.getppid()}
    while True:
        time.sleep(INTERVAL)
        check_once(limit, skip)
