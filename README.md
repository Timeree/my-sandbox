# mybox

把一个 HTTP 入口变成 TCP 隧道。一条 WebSocket 承载所有连接，`mybox connect` 直达远程 shell（`ssh` 是它的别名），`-f` 转发任意端口，`--ssh`/`--ftp` 顺手把 ssh/FTP 服务拉到你本地。

纯标准库，无第三方依赖。

## 安装

```bash
pip install git+https://github.com/Timeree/my-sandbox.git
```

`git clone` 被网络掐断时，改用归档包（GitHub 侧有几分钟缓存，可能落后一个提交）：

```bash
pip install https://codeload.github.com/Timeree/my-sandbox/tar.gz/refs/heads/main
```

升级到最新提交：

```bash
mybox update
```

## 服务端

```bash
mybox serve --port 3000
mybox serve -p              # 运行时生成随机密码并打印
mybox serve -p ABCD1234     # 指定密码
```

| 参数 | 默认值 | 说明 |
|---|---|---|
| `-p`, `--password` | 无 | 握手口令校验，见下 |
| `--port` | `$PORT` 或 `3000` | HTTP/WebSocket 监听端口 |
| `--ssh-port` | `$SSH_PORT` 或 `22` | SSH 端口，按需拉起 sshd |
| `--ftp-port` | `$FTP_PORT` 或 `2121` | 内置 FTP 端口，随 serve 一起常驻 |
| `--xterm` | 关 | 开启浏览器网页终端 `/my-sandbox/xterm`（默认关闭） |
| `--shell-password` | `$MYBOX_PASS` 或 `myboxpass` | 网页终端登录 sshd 用的密码 |
| `--mem-guard` | `0.9` | 内存守护阈值；已用内存达此比例时每 6 秒检查、杀掉占用最多的进程 |
| `--no-mem-guard` | 关 | 关闭内存守护（默认开启） |

只接受 `/my-sandbox` 的 WebSocket 升级；开 `--xterm` 时额外接受 `/my-sandbox/xterm/ws`，其余 404。

### 内存守护

`mybox serve` 默认在后台每 12 秒采一次内存：优先读 cgroup v2（`memory.current` 减去可回收的 `inactive_file`），没有 cgroup 时回退 `/proc/meminfo`。已用比例达到 `--mem-guard`（默认 `0.9`，即 90%）时，按 `VmRSS` 从大到小杀进程，累计释放至少总内存的 20%（不够就继续往下找），**每轮最多杀 3 个**，日志打到 stderr：

```
mybox serve: mem guard on: when memory >= 90%, kill the largest non-opencode/non-codebuddy processes until 20% of RAM is freed, checked every 12s (disable with --no-mem-guard)
mybox memguard: mem 93% >= 90%, killed pid 12345 (rss 2048 MiB) python3 /app/worker.py
mybox memguard: freed ~1600 MiB across 2 process(es), target 1600 MiB (20%)
```

- 不会杀自己（`serve` 进程及其父进程）和 PID 1。
- **白名单进程永不杀**：`mybox`、`opencode`、`codebuddy`、`fish`（登录 shell，含 `-fish`），以及沙箱基础设施 `sandbox-proxy`/`sandbox-proxy-mock`/`terminal/app`/`local-proxy`/`api`/`envd`/`workspace-init`/`PM2`/`dockerd`/`containerd`/`sshd`/`systemd` 等；即使占用最多也会跳过。
- **不杀 RSS < 100 MiB 的进程**，避免下探时误伤小守护进程。
- 每次按 `VmRSS` 从大到小杀，累计达到总内存的 20% **或杀满 3 个**即停；本轮没到 20% 就 12 秒后继续。
- 击杀记录同时追加到 `/tmp/mybox-memguard.log`（带时间戳，超过 1 MiB 轮转为 `.1`），即使 serve 输出到终端也能事后查。
- `--no-mem-guard` 关闭；`mybox serve --mem-guard 0.8` 改阈值。

### 浏览器网页终端

`mybox serve --xterm` 开启后，打开 `/my-sandbox/xterm` 就是个可直接用的 root shell，不必装客户端、不必 `mybox add`：

```
https://host/my-sandbox/xterm?token=XXX
```

- 前端 xterm.js 走 CDN 加载，服务端只发一页 HTML，零新增依赖；打不开 CDN 的浏览器需自带网络。
- 打开页面后自动连 `/my-sandbox/xterm/ws`，服务端用 sshpass 登录本地 sshd（`--shell-password`，默认 `myboxpass`），为每条连接开一个独立的登录会话。**环境和 `mybox ssh` 完全一致**：默认 shell（如 fish）、登录目录、`SSH_*` 变量都由 sshd 会话决定，不是 serve 进程自己的 shell 环境。
- 每条连接的会话独立，断开即终止；sshpass 进程组和远端 sshd 会话一起清理，不残留。
- 页面尺寸固定、不可滚动，禁用了浏览器的整页缩放；在终端上**双指捏合**缩放字号（8–32px），缩放后立即重新适配行列。
- 开了 `-p` 时页面和它的 WebSocket 都校验 `p`，把 `p=<密码>` 加进 URL 即可（`?token=XXX&p=ABCD1234`），无密码或密码错误返回 401。
- 默认关闭，页面和 WebSocket 都返回 404；`mybox serve --xterm` 显式开启后才可用，启动时日志从 `xterm terminal disabled (enable with --xterm)` 变成 `xterm terminal enabled at http://localhost:<端口>/my-sandbox/xterm`。
- 这是功能完整的 root shell，鉴权只靠入口 URL 和服务端 `-p`，**不要裸奔公网**。

### 握手密码 `-p`

这是入口 URL 自带的鉴权之外、由服务端自己把关的一层校验，只在服务端开启：

- 不带 `-p`：不校验，行为同旧版。
- `mybox serve -p`：启动时生成一个 8 位 base32 随机密码（如 `S4FBA7WS`），打印在启动信息里。
- `mybox serve -p ABCD1234`：用指定密码。

开启后，客户端的 GET 请求必须带 `p=<密码>`，否则服务端返回 401、握手不通过。把密码作为 URL 的 query 参数即可，它会原样进入握手请求：

```bash
mybox add "https://host/my-sandbox?token=XXX&p=ABCD1234"
```

`add` 的连通探测和 `ssh` 都会自动携带这个 `p`。密码等同凭据，别和 URL 一起外泄。

### 直连端口（URL 路径）

端口写在路径里：`/my-sandbox/<端口>/`。服务端收到普通 HTTP 请求时不再走沙箱隧道，而是直接反向代理到沙箱内的 `127.0.0.1:<端口>`。沙箱里跑的 Web 服务（Gradio、Jupyter、静态站等）可以就这么从浏览器直接打开，不必先 `mybox connect -f`：

```
https://host/my-sandbox/8080/?token=XXX
```

- 端口后的路径原样转给后端：`/my-sandbox/8080/api?page=2` → 后端 `/api?page=2`。
- `p` 是控制参数，不会转给后端；其余 query 原样转发。
- 支持 GET/POST/PUT/DELETE/PATCH/HEAD/OPTIONS，请求体和响应原样透传。
- 路径式让 Web 应用可以把 root path 配成 `/my-sandbox/8080`，页面里的资源请求自动带端口前缀。若应用没配 root path，首次响应会种 `mybox_port` cookie，之后不带端口前缀的请求（如页面里的 `/app.js`）仍按同一端口代理，作为兜底。cookie 一天有效。
- WebSocket 升级请求（`mybox connect` 等）仍走 `/my-sandbox`，不受端口路径影响。
- 服务端开了 `-p` 时这个代理同样校验 `p`（首次带上即可，之后靠 cookie）。
- 后端连不上返回 502。这个代理能访问沙箱内任意本地端口，鉴权只靠入口 URL 自带的鉴权和服务端 `-p`，**同样不要裸奔公网**。

`mybox serve` 起来就会在 `--ftp-port` 上常驻一个 **无用户名密码、全权限、根目录 `/`** 的 FTP 服务。客户端连不连由自己决定，不连它也不占隧道。因为无认证又能读写整个文件系统，**不要把这个端口直接暴露在公网**，只通过 SSH 隧道访问。

## 客户端

```bash
mybox add https://host/my-sandbox?token=XXX     # name 自动生成 box1、box2...
mybox add prod https://host/my-sandbox?token=XXX
mybox ls
mybox rename prod production
mybox connect prod
mybox ssh https://host/my-sandbox?token=XXX    # 直接给链接连，不保存记录
```

### `mybox add [name] [url]`

只给一个参数时视为 url，name 依次自动生成 `box1`、`box2`。保存前会真的建立一次 WebSocket 握手，连不上直接失败，不会存入坏记录。

省略路径或只给 `/` 时自动补成 `/my-sandbox`，保持链接可读。

配置存在 `~/.config/mybox/boxes.json`（权限 600，url 里的鉴权参数等同凭据）。可用 `MYBOX_CONFIG_DIR` 改目录。

### `mybox connect [name]`（`ssh` 是别名）

`mybox ssh` 与 `mybox connect` 完全等价，两者跑的是同一套逻辑。name 省略时取第一个 box。name 也可以直接是一个 `http(s)://` 链接，此时不改动本地记录，连一次就用。自动完成建隧道、分配本地端口、填充密码，不需要再手动 `ssh`。

```bash
mybox connect                          # 第一个 box
mybox ssh https://host/my-sandbox?token=XXX   # 直接用链接，不保存
mybox connect prod                     # 指定 box
mybox connect prod -f 8080            # 远端 8080 → 本地 8080（单边写法）
mybox connect prod -f 8080:9080       # 远端 8080 → 本地 9080
mybox connect prod -f 8080:9080,3306:9306
mybox connect prod --ssh 2222         # 把远端 ssh(22) 额外映射到本地 2222
mybox connect prod --local-port 2222  # 固定本地 shell 用的 ssh 端口，默认随机
mybox connect prod --ftp 35121        # 把内置 FTP 映射到本地 35121
mybox connect prod --kill-stale       # 清理占用固定本地端口的残留进程后再连
mybox connect prod -- ls -l /var/log  # -- 之后的参数原样交给 ssh
```

`--` 后面的东西不会经过 mybox 解析，选项插在目标主机之前，命令跟在主机之后，跟原生 `ssh` 完全一致。因此可以用它做初始自动执行，或者干任何 mybox 没封装的事：

```bash
mybox connect prod -- 'uptime; df -h'
mybox connect prod -- -t 'cd /app && ls; exec bash'   # 进目录、看一眼、留在 shell 里
mybox connect prod -- -L 9090:localhost:80 -N         # 只做端口转发
mybox connect prod -- -f -L 9090:localhost:80         # ssh 自己的 -f，后台运行
```

注意 mybox 自己也占用了 `-f`（转发），要用 ssh 的 `-f` 必须放到 `--` 之后。多条命令要整体加引号传一个字符串，否则会被 ssh 按空格重新拼接。

ssh 会话结束时，所有由它拉起的本地监听端口会一起关闭——包括 `--ftp`、`-f` 的转发端口、FTP 被动模式临时开的数据端口，以及本地 ssh 端口。不需要手动清理。

如果上次连接被强制中断（设备内存不足进程被杀、强关终端），`finally` 来不及执行，固定本地端口可能被残留进程占住，重连时报 `Address already in use`。加 `--kill-stale` 会在监听前找出占用这些固定端口的进程并终止，然后重连：

```bash
mybox connect prod --local-port 2222 --ftp 35121 --kill-stale
```

只处理显式固定的端口（`--local-port`、`--ftp`、`-f` 的本地端口），不会碰随机端口，也不会终止自己或父进程。定位占用进程优先查 `/proc`（LISTEN、ESTABLISHED、CLOSE_WAIT 等所有 TCP 状态），查不到再回退 `lsof`；`SIGTERM` 无效时升级 `SIGKILL`。连接时若端口仍被占，会就地再清一次并重试。

清理过程在 stderr 打诊断，例如 `port 35121: 1 holder(s)` / `killed stale pid 12345`。若清理后该端口仍被占用（占用者不可见，如跨网络命名空间或其他用户的 socket），直接失败并报 `cannot listen: [Errno 98] Address already in use on 127.0.0.1:35121`，不会擅自换端口。此时需自行释放该端口或换一个本地端口。

连接过程会在 stderr 打日志，每步一行，方便定位卡在哪：

```
[mybox] connecting to prod: wss://host/my-sandbox?token=XXX
[mybox] tunnel ready
[mybox] listening: ssh 127.0.0.1:41235, ftp 35121
[mybox] sshd ok: SSH-2.0-OpenSSH_9.6p1 Ubuntu-3ubuntu13.20
```

启动 ssh 前会先读一次远端 SSH banner。如果隧道通了但远端 sshd 没起，会直接报 `sshd on the box did not answer (remote port 22): connection closed before SSH banner`，不会让你对着空窗口猜。日志走 stderr，不污染 shell 输出。

| 参数 | 说明 |
|---|---|
| `-f/--forward [REMOTE:]LOCAL` | 端口转发：`PORT` 等价于 `PORT:PORT`，`REMOTE:LOCAL` 指定两端；逗号分隔或重复给出；`ftp:REMOTE:LOCAL` 强制按 FTP 处理 |
| `--ssh LOCAL_PORT` | 把远端 ssh（`--remote-port`，默认 22）额外映射到本地该端口，与 `--ftp` 对称 |
| `--ftp LOCAL_PORT` | 把远端 2121 的 FTP 映射到本地该端口，带被动模式改写 |
| `--remote-port` | 远端 sshd 端口，默认 22 |
| `--local-port` | 本地 ssh 端口，默认随机空闲端口 |
| `--user` | 登录用户，默认 `$MYBOX_USER` 或 `root` |
| `--password` | 登录密码，默认 `$MYBOX_PASS` 或 `myboxpass` |
| `-- ...` | 之后的内容原样传给 ssh（选项/命令/转发） |

`-f` 支持两种写法：`PORT` 是 `PORT:PORT` 的简写（远端和本地同为 8080），`REMOTE:LOCAL` 分别指定两端；两者可以混用，用逗号分隔或重复给 `-f`。`--ssh LOCAL_PORT` 等价于把远端 ssh 服务（默认 22，可用 `--remote-port` 改）额外转发到本地端口，与 `--ftp` 一样是纯 TCP 转发。

`-f` 是纯 TCP 转发，不带协议感知。转发 21 或 2121 端口时会自动接管 FTP 被动模式（改写 `227`/`229` 里的地址端口，每个数据连接单独开一条流），所以 FileZilla 可以直接连本地端口。

### FTP

服务端的 FTP 跟着 `mybox serve` 常驻，客户端一条参数接上：

```bash
mybox connect prod --ftp 35121
# FTP 客户端连 127.0.0.1:35121，用户名密码随便填
```

`--ftp` 走的就是 `-f 2121:LOCAL`，额外带上被动模式改写（自动替换 `227`/`229` 里的地址端口，每条数据连接单独开流），FileZilla 直接可用。`--ftp` 可以和 `-f`、`--` 混用：

```bash
mybox connect prod --ftp 35121 -f 8080:9080
mybox connect prod --ftp 35121 -- -L 9090:localhost:80
```

服务端改了 `--ftp-port` 时，客户端用完整写法标注：

```bash
mybox connect prod -f ftp:3121:13121
```

### `mybox ls`（别名 `list`）

```
box1  https://host/my-sandbox?token=XXX
prod  https://other/my-sandbox?token=YYY
```

### `mybox remove [name]`（别名 `rm`）

从记录表里移除一条 box，只删本地记录，不影响远端服务。name 省略时取第一条：

```bash
mybox remove prod
mybox remove        # 删第一条
```

### `mybox rename [old] new`

给记录改名，只改本地 key，url 不变。省略 old 时取第一条：

```bash
mybox rename prod production
mybox rename production   # 第一条改名为 production
```

新名已存在会拒绝，避免覆盖记录。

### `mybox update`

从仓库拉最新提交并覆盖安装：

```bash
mybox update
# 等价于 python -m pip install --upgrade --force-reinstall --no-deps git+https://github.com/Timeree/my-sandbox.git@main
```

`--force-reinstall` 保证覆盖安装，不会因为版本号相同被 pip 跳过。用当前解释器的 pip，装进 `mybox` 自身所在的环境。

## 技术细节

- 一条 WebSocket 复用所有 TCP 流：帧头 `sid(4) + kind(1)`，kind 为 `DATA / OPEN / FIN / RESET`。
- 每个流独立发送队列和写线程，共享读循环只做非阻塞入队；某条流的对端不读只堵它自己，不会拖垮整条隧道。队列有上限，积压溢出时丢弃该流而非无限占内存。
- 半关闭而非硬断：一侧 `shutdown(SHUT_WR)` 转成 FIN 帧，两个方向都 FIN 且写线程排空后才关闭 socket，避免发送缓冲区里的数据被丢弃。
- 服务端对 `--ssh-port` 做健康探测，缺失时拉起 sshd，轮询等待就绪后建连。
- 两端 `TCP_NODELAY` 加内核 `SO_KEEPALIVE`，关掉 Nagle 与延迟 ACK 叠加出的 40ms 固定停顿。
- FTP 省往返：FTP 的慢主要来自每条命令一次的跨网关 RTT（本地吞吐 200MB/s，但 RTT 50ms 时掉到个位数 MB/s）。为此把能省的命令尽量留在本地或合并：
  - `USER/PASS/SYST/FEAT/OPTS/TYPE/NOOP` 等回复固定的命令由客户端本地应答，不走隧道；鉴权仍在入口 URL 和 WebSocket 握手的 `-p` 层，不受影响。
  - 转发 `MLSD/LIST/NLST/RETR/STOR` 时在同一帧里补一条 `PASV`，下一轮 `PASV` 直接命中缓存，省掉一个 RTT。
  - 服务端内置 FTP 支持 `MLSD`（FileZilla 等现代客户端优先用它列目录），避免 `502` 回退到 `LIST` 多花往返。
- 15 秒 WebSocket ping 双向保活，断线自动重连。

## 限制

- 依赖 WebSocket 升级，反向代理需放行 `Upgrade`。
- 服务端进程需常驻；宿主休眠或重启后需重新拉起。
- 只转发 TCP，不处理 UDP。
- `-f` 只对 21、2121 这两个端口做 FTP 被动模式改写，其他协议的多通道（SIP 等）数据连接仍需自行固定端口转发。
