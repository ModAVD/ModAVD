# NextDisplay 本地会话协议 v1

[回放](replay.json)和[摘要](manifest.json)固定画面与输入行为。[控制配置](control.json)给出签名角色、引擎版本和输入锁前缀，原版构建号取自摘要中的 `engine_build`，自编版取自控制配置中的 `custom_engine_build`。Manager 要求发现记录的构建号与校验过的当前引擎匹配，窗口仅接受这两个确定的版本字符串。本文定义同版本的控制连接。Manager 只负责本地控制，gRPC 客户端在 NextDisplay 内。

## 进程和寻址

Manager 在每个工作区的实例启动锁下取得已就绪的 N11 进程和本轮开机标识。它通过 NSWorkspace 创建新的应用实例，传入 `--listen --rendezvous <id>`，可选 `--peer-manifest <label>`。两者都是独立随机的 16 个小写十六进制字符。Launch Services 可在参数开头或末尾添加一个 `-psn_<高位>_<低位>`，两段均为十进制无符号 32 位整数。Manager 逐项核对其余参数，包括随机会合标识，并记录 Launch Services 返回的 PID 和内核进程创建时间（Unix 微秒）。

两端从 `confstr(_CS_DARWIN_USER_TEMP_DIR)` 取得用户临时根，解析真实路径并核对前缀、属主与模式。端点为根下的 `mv.<id>/w`。规范化路径最多 102 个 UTF-8 字节，超出即报 `socket_path_too_long`。目录 0700，socket 0600。禁止传入路径、跟随链接、复用已有目录或替换别人的节点。窗口打开新建目录时取得非阻塞独占锁，核对目录身份后再绑定 socket。输入锁名为 `mv.input.<QEMU PID>.<进程创建时间>`。窗口持锁至清理完成，只移除仍属于它的 socket、输入锁及空目录。

- 两端在每条连接上用 `LOCAL_PEERTOKEN` 核对有效 UID、登录 UID 和审计会话。将完整 audit token 交给 `SecCodeCopyGuestWithAttributes` 的 `kSecGuestAttributeAudit` 及 `SecCodeCheckValidity`。挑战后再次验证。Manager 还比对已登记的 PID 与创建时间。
- 默认要求双方都由同一团队的 Developer ID Application 签名。控制端只接受 `org.modavd.cli`、`org.modavd.manager-cli` 或 `org.modavd.manager`，窗口只接受 `org.modavd.NextDisplay.lab`。三种控制端可以接管同一会话。
- 本地 ad-hoc 联调显式指定清单标签。私有根下的 `mv.peer.<label>` 是当前用户所有、单硬链接、0600 的普通文件。旧联调模式两行依次为控制端和窗口的 CDHash。已登记的安装使用四行，依次为 CLI、窗口、tools 中的 Manager、Manager 应用。四行模式同时校验每行对应的签名标识。每行 40 个小写十六进制字符并以 LF 结束，各行必须不同。只传标签。清单、摘要和凭据都不进入命令行或日志。手工联调在所有实例停止后移除清单，四行模式由 Manager 每次创建窗口时随机生成标签，交接完成或失败后清理本次文件。
- 四行登记由用户主动运行 [next_display.py](../../../../ports/macos/next_display.py)。脚本要求当前用户拥有的可信安装，严格检查四个程序的签名、各自角色和权限。记录在 `~/Library/Application Support/ModAVD/NextDisplay/<key>.pair`（目录 0700、文件 0600），key 是四个程序共同安装根目录的规范绝对路径 UTF-8 字节的 SHA-256 小写十六进制。登记仅在本机生效。Manager 从自身可执行文件反推固定安装根，不采用所选数据目录中的配对文件。

## 消息

一个 Unix stream 连接只处理一条命令。每帧为 4 字节大端无符号长度和 1 至 65536 字节的 JSON 对象。只使用受限 ASCII 字符串和正整数，不使用嵌套、转义或重复字段。未知字段、版本错误或非法 FD 使连接失败。

| 顺序 | 发送方 | 字段 |
| --- | --- | --- |
| 1 | Manager | `window_protocol=1`、`window_session_id`、`launch_id`、`boot_id`、`request_id`、`command`、`client_nonce` |
| 2 | 窗口 | 完整回显第 1 帧并增加一次性 `nonce` 与 `state="Challenge"` |
| 3 | Manager | 第 1 帧全部字段及收到的 `nonce`。仅首次 `Attach` 增加下列必要字段和心跳 FD，可另带输入法声明与对应 FD |
| 4 | 窗口 | 第 1 帧全部字段、`nonce`、`state`，拒绝时另带 `error`。绝不回显交接内容 |

会话 ID、请求 ID 和两个随机数均为 32 个小写十六进制字符。启动 ID 由 1 至 64 个字母、数字、下划线或连字符组成。开机 ID 为小写 UUID。每次重试都重新挑战。挑战、命令或会话三元组错配返回 `Rejected / stale_session`，不会改变现有授权。

`Attach` 的附加字段为 `qemu_pid`、`qemu_created`（Unix 微秒）、`grpc_port`（127.0.0.1，1024 至 65535）及 `grpc_token`（1 至 8192 个可见 ASCII，排除引号、反斜杠和空格）。凭据只从验证过的本轮发现记录读取，在鉴权后用一次 `sendmsg` 发送，随后清零临时缓冲。该帧的长度前缀首字节必须随附 `SCM_RIGHTS`。第一个 FD 固定为只读心跳 Unix socketpair 端点。接收端设置 `FD_CLOEXEC` 和 `SO_NOSIGPIPE`，拒绝可写心跳、其他类型、多余或缺少的 FD。

只有附带 `"ime_stream":"commit-v1"` 的 Attach 可以并且必须再传一个本地双向 Unix socketpair 端点。独立的 Manager 子进程绑定本轮启动、开机 ID 和 QEMU 身份，窗口端无法获得 ADB 连接。每条提交为 4 字节大端长度和 1 至 1024 字节 UTF-8 文本，只允许有输入授权的会话发送。按序等待一个状态字节。0 代表已发到输入法，不保证应用显示。1 代表没有输入焦点，2 代表不可用，3 代表结果不确定。超时、未知状态、短写或断连均停止使用该通道，不重发。缺少输入法通道时保留普通按键。

## 授权与回收

1. Manager 先通过私有 ADB 核验会话、客体开机 ID 和首条心跳，再启动窗口。上述任一步失败都可立即重试。Manager 在每个根的 `avd/.mas_<i>.window` 以 0600 权限原子写入会话、进程、请求及阶段 `pending`。交接前失败时只放弃本次启动的实例和匹配的未发送记录。窗口用 QEMU 的 PID 和创建时间加独占锁。收到有效的 `Attach` 后立即回复 `Preparing`，允许 Manager 在等待首帧期间查询 `Status` 或发送 `Revoke`。确认实际 N11 版本、认证、首帧或待机帧以及心跳后，状态由 `Preparing` 变为 `Ready`。此时所有输入仍禁用。
2. Manager 持久化 `granted` 后，用同一三元组及原请求 ID 发送 `Commit`。窗口此时才开放输入并显示，回复 `Active`。Manager 记录 `active`，用这份回执返回启动结果并关闭自己的心跳副本。控制连接 EOF 和 CLI 退出都不撤权。
3. 回执丢失时，对原进程发 `Status`。仍在准备则有界等待，`Ready` 可重试同一 `Commit`，`Active` 可恢复记录。绝不重发凭据或因回执丢失撤销授权。`Activate` 和 `Reveal` 恢复窗口，`Hide` 暂时隐藏。隐藏不取消授权。重复的 `Commit` 不再显示已隐藏的窗口。已授权会话在心跳有效的画面重连期间保持 `Active`，直到新首帧到达才重新接受输入。
4. Manager 只向经核验的当前根私有 ADB 服务发 `host:transport-id:<id>`，选择成功后启动固定只读循环。每秒输出一次开机 ID 加 LF。独立转发器仅复制已选定的 shell v2 标准输出流，窗口拿不到 ADB 连接或写端。帧首字节为 1，接 4 字节小端长度和最多 37 字节的行片段。只有完整且匹配的开机 ID 刷新时钟。监听器使用 `CLOCK_UPTIME_RAW`，睡眠不消耗心跳和授权等待时间。无首条心跳或连续 3 秒无有效心跳、EOF、错帧、开机 ID 改变或 QEMU 消失时立即禁止输入，关闭会话。失去身份证据后禁止补发释放事件。
5. `Revoke`、`Detach` 和用户关闭窗口会阻止新输入。原目标仍可信时先释放按键和触点，再排空 RPC，关闭 gRPC 与心跳，清理端点。控制命令成功时回复 `Closed`。窗口不关机。Manager 的正常停机先尝试撤销匹配窗口，无法确认时记录原因码，随后独立核验客体、同步、再次核验、发送 `emu kill` 并等待释放。

Manager 的交接总时限为 30 秒。窗口未收到交接时在 30 秒后退出，收到后等待提交最多 20 秒。停止时撤权最多占用 5 秒。若窗口被强制终止，下一次重挂或停止时，Manager 只尝试回收与本轮租约相符且原进程已退出的节点。回收前必须能取得非阻塞独占锁，核对节点身份，残留 socket 还须明确拒绝连接。不会扫描临时目录或按 PID 结束进程。
