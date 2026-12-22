import os
import signal
import sys
import time

INTERVAL = 12
KILL_FRACTION = 0.20
MAX_KILLS = 3
# 不杀 RSS 低于此值的进程
MIN_RSS = 100 * 1024 * 1024
# 白名单：这些进程永远不杀（opencode/codebuddy/mybox + 沙箱基础设施）
PROTECTED = (
    "mybox", "codebuddy", "opencode", "fish",
    "sandbox-proxy", "sandbox-proxy-mock", "pm2", "dockerd", "containerd",
    "sshd", "systemd", "init", "api", "envd",
)
# 路径/命令行标记（统一小写，匹配时 cmdline 已 lower）
PROTECTED_MARKERS = (
    b"/.opencode/", b"/opencode/bin/", b"/opencode-pty/",
    b"/terminal/app", b"/local-proxy", b"/sandbox-proxy",
    b"/.plnpykfp4crfftgc1/", b"e2b-envd", b"/workspace-init/",
)
LOG_FILE = "/tmp/mybox-memguard.log"


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S") + " " + msg
    try:
        if os.path.getsize(LOG_FILE) > 1024 * 1024:
            os.replace(LOG_FILE, LOG_FILE + ".1")
    except OSError:
        pass
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass
    print("mybox memguard: " + msg, file=sys.stderr, flush=True)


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
    # 登录 shell 的 argv[0] 可能是 "-fish" / "-bash"，先去掉前导 "-"
    return os.path.basename(text).lower().lstrip("-").startswith(PROTECTED)


def is_protected(pid):
    """True for opencode/codebuddy binaries, daemons and their shells."""
    try:
        if open(f"/proc/{pid}/comm").read().strip().lower().lstrip("-").startswith(PROTECTED):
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
    # 逐个参数看 basename（node /path/opencode 这种），不用整串子串匹配，
    # 避免把参数里带 /tmp/opencode/... 的普通进程误判。
    for arg in raw.split(b"\0"):
        if arg and _protected_name(arg.decode(errors="replace")):
            return True
    low = raw.lower()
    if b"codebuddy" in low or b"code-buddy" in low:
        return True
    return any(marker in low for marker in PROTECTED_MARKERS)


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
        if rss >= MIN_RSS:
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
        if freed >= target or killed >= MAX_KILLS:
            break
        desc = cmdline(pid)
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError as exc:
            log(f"cannot kill pid {pid}: {exc}")
            continue
        freed += rss
        killed += 1
        log(f"mem {ratio:.0%} >= {limit:.0%}, killed pid {pid} (rss {rss >> 20} MiB) {desc}")
    if killed:
        log(f"freed ~{freed >> 20} MiB across {killed} process(es), "
            f"target {target >> 20} MiB ({KILL_FRACTION:.0%}), max {MAX_KILLS}/round")


def run(limit):
    skip = {os.getpid(), os.getppid()}
    log(f"active: interval={INTERVAL}s, target={KILL_FRACTION:.0%}, "
        f"max={MAX_KILLS}/round, whitelist={','.join(PROTECTED)}")
    while True:
        time.sleep(INTERVAL)
        check_once(limit, skip)
