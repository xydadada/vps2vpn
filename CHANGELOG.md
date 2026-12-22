# Changelog

## 0.2.63

- Billing: when a new period has begun, usage and top-ups are credited to the new period instead of being wiped by the reset that follows (#505); a renewed account and invite shares take effect in the same pass (#512); deleting an inviter keeps charging shares still in use below a paused branch (#530); "last 30 days" is 30 panel days (#527); extending by days keeps the end of the day across a clock change (#542); a request on an account made unlimited meanwhile stays pending (#514).
  流量账：新一期开始后，先结清上一期，再记这次的流量或加量，不会被随后的重置清掉（#505）；续期和邀请额度当轮生效（#512）；删除中间邀请人后，暂停分支下仍在用的额度继续扣（#530）；「近 30 天」就是面板时区的 30 天（#527）；延期跨夏令时仍到当天结束（#542）；申请期间改成不限量的账号，申请保持待处理（#514）。
- Panel: creating accounts, adding data and extending can be retried safely after a lost answer (no second grant), and say who was skipped (#523, #551, #555, #557); two windows can no longer create names that differ only in case, which made a backup unrestorable (#552); saving a note no longer overwrites a newer quota or widens server access, and an empty quota is refused instead of meaning unlimited (#550); bulk actions only touch visible users (#532); switches show the saved state and forms keep new edits (#503).
  面板：开通、加量、延期在回执丢失后可以放心重试，不会重复入账，并说明跳过了谁（#523、#551、#555、#557）；两个窗口不能再创建只差大小写的重名账号（以前会让备份无法恢复，#552）；改备注不再覆盖新额度或放宽服务器范围，额度留空会被拒绝，不再当成不限量（#550）；批量操作只作用于看得见的用户（#532）；开关显示实际保存的状态，表单保留新输入（#503）。
- Members: full routing lists survive saving and backups (#553); invite codes show what registration really gives, and exact room to share (#493, #526); feedback keeps drafts and marks a reply read only once seen (#498, #500); phone imports (#508) and phone layouts (#492, #554, #556).
  会员：分流列表写满后也能保存和恢复备份（#553）；邀请码显示注册时实际得到的设置和准确的可分额度（#493、#526）；反馈保留草稿，看到回复才算已读（#498、#500）；手机导入（#508）和手机排版（#492、#554、#556）。
- Subscriptions: the AI group no longer moves by itself to dear or maintenance servers in Clash and Shadowrocket (#544); DNS follows the same order as routing (#539); an edited long list gets a new cache file (#538); servers with the same name stay apart (#509); smaller, faster files (#546).
  订阅：Clash 和小火箭的 AI 分组不会再自动切到高倍率或维护中的服务器（#544）；DNS 顺序和分流一致（#539）；改过的长列表换新缓存文件（#538）；同名服务器分开显示（#509）；生成更快、文件更小（#546）。
- Network: joined servers and other requests share one time limit across addresses, and a dead first address no longer uses it all up (#504, #531). `GET api/me?part=client` is a short answer for the app (#488); syncs no longer rebuild unchanged subscription versions (#502).
  网络：连接子服务器和其他请求时，多个地址共用一个总时限，第一个地址不通也不会耗尽时间（#504、#531）。`GET api/me?part=client` 给客户端精简响应（#488）；同步不再重算没变的订阅版本（#502）。
- Panel and member center layout: cards no longer stretch into blank blocks beside a longer one (Members, Servers, Settings, Health, member center); the Servers page has one card for adding a server (the one-line command first, the join code folded) and shows each server's rate on its button; Settings has a row of section buttons that stays at the top; phones get a one-line header; Overview notices are sentences and open the page they are about; chart values are round ("10 GB", not "9.31 GB") and stand beside the bars; grey text has more contrast; "Add user" shows only on Overview and Users.
  面板和会员中心排版：短卡片不再被旁边的长卡片撑出大片空白（会员与邀请、多服务器、协议与设置、体检与维护、会员中心）；多服务器页把添加服务器收进一张卡片（先给一行命令，加入码折叠起来），倍率直接写在按钮上；协议与设置页顶部有一排常驻的分区按钮；手机顶栏只占一行；总览提示改成完整的句子，点击「查看」直接到对应页面；图表刻度取整（「10 GB」，不再是「9.31 GB」），写在柱子左边；灰色小字更清楚；「添加用户」只在总览和用户页显示。
- Copy buttons (panel, member center) now also work where the browser gives no clipboard access: pages opened over plain HTTP and some in-app browsers. If the browser refuses that too, the dialog has a real Copy button instead of only an OK. Import buttons no longer stay silent when the app is not installed: the page says so and offers the subscription link, and says that Shadowrocket only runs on Apple devices.
  复制按钮（面板、会员中心）在浏览器不给剪贴板权限时也能用了，例如用 HTTP 打开的页面和部分 App 的内置浏览器；仍被拒绝时，弹窗里有真正的「复制」按钮，不再只有「确定」。点击导入按钮后，如果这台设备没有安装对应客户端，页面会说明原因并给出订阅链接，不再毫无反应；在安卓和 Windows 上点击「小火箭」会提示它只有苹果设备能用。
- Tests: `tests/upgrade_from_release.sh` installs the previous published release on a clean machine and upgrades it to this version, checking accounts, usage, sign-in, links and cores; it runs on every push, and after a release once more through `vps2vpn upgrade` with the published, signed files.
  测试：`tests/upgrade_from_release.sh` 在全新机器上先装上一个发布版再升级到这一版，核对账号、用量、登录、链接和内核；每次推送都跑，发布后再用 `vps2vpn upgrade` 对正式发布的签名文件跑一遍。

## 0.2.62

- Panel Overview: the 5-second poll now asks only for what changes that often (speeds, who is online, health, log, waiting requests) instead of every account's whole row; the whole state still loads every 30 seconds, on Refresh, after every change and on other pages (#442). With 2000 accounts one poll took about 40 ms and 59 KB (gzip); now about 3 ms and under 1 KB.
  面板首页：每 5 秒的刷新只拉变化快的部分（速度、谁在线、服务器状态、日志、待处理申请），不再每次把所有账号整行重算；完整数据仍然每 30 秒、点「刷新」、每次修改后以及在其他页面时照常拉（#442）。2000 个账号时一次刷新从约 40 ms、59 KB（gzip）降到约 3 ms、不到 1 KB。

- `vps2vpn upgrade --all` from a shell on the main server, when the main server itself needed the upgrade, ended the run at once ("main: upgrade did not finish") and upgraded no joined server: the panel's scheduler stepped the run before the command had recorded its own upgrade as running. It now waits for it (up to 10 minutes). The panel button and Telegram were not affected. Seen on the 0.2.61 production upgrade; running the same command again upgraded the joined servers.
  主服务器上用命令行 `vps2vpn upgrade --all`、且主服务器自己也要升级时，这次「全部升级」一开始就被记成失败（「main: upgrade did not finish」），子服务器一台都没升：命令还没把自己的升级记成「进行中」，面板的定时检查就先判了。现在会等它（最多 10 分钟）。面板按钮和 Telegram 不受影响。0.2.61 升级正式服务器时遇到；再跑一次同一条命令后子服务器都升好了。
- **A core that keeps crashing is reported** (#430). systemd restarts a crashed core within seconds, so it looked fine; the panel now reads systemd's count of its own automatic restarts every minute (restarts after a settings change, the watchdog or an upgrade are not in it), Telegram says when one core crashed 3 times within an hour (at most every 6 hours), and the health check gets a "core restarts" line.
  **内核反复崩溃会告警**（#430）。内核崩溃后 systemd 几秒内就把它拉起来，以前看上去一切正常；现在面板每分钟读一次 systemd 自己做的自动重启次数（改设置、看门狗、升级时的重启不算在内），某个内核一小时内崩溃 3 次就发 Telegram（最多 6 小时一次），体检里多了「内核崩溃次数」一项。
- The system log (journald) keeps at most 5% of the disk, between 50 MB and 500 MB (its own default is 10%, up to 4 GB), unless the server's owner set a limit; uninstalling takes it away again (#430).
  系统日志（journald）最多占磁盘的 5%，在 50 MB 到 500 MB 之间（它自己的默认是 10%、最多 4 GB）；服务器主人自己设过上限的不动；卸载时恢复原样（#430）。
- `tools/soak.py` (development, run on the test server): records memory, open files and automatic restarts of the panel and cores, database / WAL / journal size and disk use to a CSV, and lists what only grew (#430).
  `tools/soak.py`（开发用，在测试服务器上跑）：把面板和内核的内存、打开的文件数、自动重启次数，数据库 / WAL / 日志大小和磁盘占用记到 CSV 里，结束时列出只涨不降的项（#430）。

## 0.2.61

- Panel polish: all eight phone dock tabs fit a 390 px screen (Health was cut off); chart axis values sit above the bars and lines; the sign-in waves stay behind the words; invite and server-state forms are one column on a phone; the member center keeps the brand name visible on a phone; the empty one-click check fills its card.
  面板打磨：手机底栏 8 个标签在 390 px 屏幕上都放得下（「体检」原来被截掉）；图表的刻度数字不再被柱子和曲线盖住；登录页的波浪线退到文字后面；邀请码和服务器状态表单在手机上改成一列；会员中心手机顶栏不再把名字挤成「vps…」；体检页没检查时卡片不再留一大块空白。

- Protocol lab (`tools/protocol-lab`, development only): QUIC clients are reopened after each simulated network change, so Hysteria 2 / TUIC runs no longer stall on a connection made before the change (#478, #481). Not part of the installed server.
  协议实验室（`tools/protocol-lab`，只在开发时用）：每次改模拟网络后重新连接 QUIC 客户端，Hysteria 2 / TUIC 测试不再卡在改之前的旧连接上（#478、#481）。不影响装在服务器上的程序。

## 0.2.60

- Overview: the live traffic chart samples every 5 seconds in the background (10 minutes kept), so it is full as soon as the panel opens; a new "Online · Top 5" card shows who is using the most right now; glass-style tabs, switches and phone dock (#471).
  总览：实时流量图后台每 5 秒取一次（保留 10 分钟），打开面板就是满的；新增「在线排行 · Top 5」，看谁现在用得最多；侧栏、开关和手机底栏换成玻璃风格（#471）。
- **Faster Hysteria 2 uploads, faster first request to a new site** (#427, #428). Measured in the protocol lab on a 1 GB server: Hysteria 2's receive windows (what one client can upload) are doubled on machines from 900 MB (16/40 MiB; 32/80 MiB from 1.8 GB; 512 MB machines unchanged): one upload went from 197 to 307 Mbit/s at 150 ms and from 103 to 198 at 250 ms. Xray now answers an expired name from its cache and looks it up again in the background (at most one hour stale); a lookup it had to wait for added ~0.15 s to the first byte. Answers were already filtered for private addresses when cached.
  **Hysteria 2 上传更快，第一次打开新网站更快**（#427、#428）。在 1 GB 测试服务器的实验室里实测：900 MB 以上的机器 Hysteria 2 接收窗口（决定一个用户能上传多快）加倍（16/40 MiB；1.8 GB 以上 32/80 MiB；512 MB 机器不变），单路上传 150 毫秒时从 197 到 307 Mbit/s，250 毫秒时从 103 到 198。Xray 遇到过期的域名先用缓存回答、后台再查（最多过期一小时）；以前要等这次查询，首字节多约 0.15 秒。缓存里的答案存进去时就已经滤掉了内网地址。
- `vps2vpn version` (and `vps2vpn --version`) prints the installed version.
  `vps2vpn version`（或 `vps2vpn --version`）显示装的是哪个版本。
- **Members set their own routing** (#468). The member center gets a "My routing" card: each of TCP first, Block ads, the AI group, the short server list, flags and moving "Auto" to higher-rate servers can follow the admin (the default) or be on / off for that member only, and members keep their own block / direct / proxy lists (up to 100 entries each). Order: the admin's block list > the member's block > direct > proxy > the admin's lists > built-in rules; the BitTorrent block stays the admin's alone. Only that member's subscription and `config_version` change; the vps2vpn app picks it up at once. Admins can close it (Members → "Members may set their own routing", on by default); a member's choices are kept in backups and moves.
  **会员自己设置分流**（#468）。会员中心多了「我的分流」：TCP 优先、屏蔽广告、AI 服务分组、精简节点列表、国旗、高倍率自动切换，每项可以「跟随管理员」（默认）或只对自己开 / 关；还可以有自己的屏蔽 / 直连 / 走代理列表（每类最多 100 条）。优先级：管理员的屏蔽列表 > 会员屏蔽 > 直连 > 走代理 > 管理员的列表 > 内置规则；禁止 BT 只有管理员能改。只改这个会员自己的订阅和 `config_version`，vps2vpn 客户端马上更新。管理员可以关掉（「会员」→「允许会员自己设置分流」，默认开）；会员的选择随备份和搬服务器一起走。
- **A rollback also puts the old proxy cores back.** The snapshot taken before an upgrade now also keeps the Xray, Hysteria or sing-box program the upgrade replaces (only those whose version changes) and the three core units; `restore.sh`, and so the automatic rollback after an upgrade whose proxy does not come back, puts them back and restarts those cores. Before, only the panel code and the database went back, so a new core that would not run stayed.
  **回退时代理内核也一起退回。** 升级前的快照现在还保存这次要换掉的 Xray、Hysteria 或 sing-box 程序（只存版本有变的）和三个内核的服务文件；`restore.sh`（以及升级后代理没起来时的自动回退）会把它们放回去并重启这些内核。以前只退回面板程序和数据库，新内核起不来的话还是起不来。

## 0.2.59

- Optional: the panel opens the cloud firewall itself (#463). On AWS Lightsail, an access key that may only change the firewall (Health & upkeep → Firewall ports) lets the panel open every port it needs, at once and after every port change. Rules are only added; the key stays on the server and is not in backups.
  可选：面板自己放行云防火墙（#463）。AWS Lightsail 上填一个只能改防火墙的访问密钥（「体检与维护」→「防火墙端口」），面板需要的端口它自己放行，换端口时也一样。只加规则；密钥只存在服务器上，不进备份。
- **Move the main server in one step** (#462). Health & upkeep → "Move to a new server" (admin password again; or `vps2vpn move-ticket`) gives one line for the new machine: it installs with the same panel port, copies everything straight from the old panel over HTTPS pinned to its certificate, and restores it. The old server then stops syncing the joined servers and sending alerts; without a domain it sends subscription and member-page requests on to the new address and shows how many accounts still come. With a domain the new panel asks for its certificate as soon as the DNS points to it.
  **一步搬主服务器**（#462）。「体检与维护」→「搬到新服务器」（再输一次管理员密码；或 `vps2vpn move-ticket`）给出一行命令，在新机器上运行：用同一个面板端口安装，走钉证书的 HTTPS 直接从旧面板拷走一切并恢复。旧服务器随后不再同步子服务器、不再发告警；没有域名时把订阅和会员中心请求转到新地址，并显示还有几个账号从旧地址来。有域名时新面板在解析指过来后马上申请证书。
- **No QUIC to proxied sites** (#426 item 8, setting `block_quic`, on by default, Settings > Routing). Clash and sing-box subscriptions refuse QUIC (HTTP/3, UDP 443) to sites that go through the proxy, so browsers and apps use TCP at once; sites reached directly (Chinese sites, banks, the owner's direct list) keep QUIC. Measured in a lab with the app's own mihomo, Xray and Hysteria 2 (150 ms round trip, 30 Mbit/s): through Reality a 10 MB download took 3.9 s over TCP and 11 s over QUIC, 4.6 s and 27 s at 3 % packet loss; through Hysteria 2 a page of 30 objects took 0.9 s and 1.4 s, 1.0 s and 14 s at 1 % loss. Over TCP only the short hop from the server to the site starts slowly and sees its losses; QUIC runs end to end over the long hop, and inside a TCP node every retransmission holds it up. Shadowrocket files are unchanged.
  **走代理的网站不再用 QUIC**（#426 第 8 项，设置 `block_quic`，默认开，「设置 › 分流」可关）。Clash 和 sing-box 订阅拒绝发往走代理网站的 QUIC（HTTP/3，UDP 443），浏览器和 App 马上改用 TCP；直连的网站（国内网站、银行、自己的直连名单）照常用 QUIC。用客户端同版 mihomo、Xray 和 Hysteria 2 实测（往返 150 毫秒、30 Mbit/s）：经 Reality 下载 10 MB，TCP 3.9 秒、QUIC 11 秒，丢包 3% 时 4.6 秒和 27 秒；经 Hysteria 2 打开 30 个文件的网页，0.9 秒和 1.4 秒，丢包 1% 时 1.0 秒和 14 秒。走 TCP 时只有服务器到网站这一小段要慢启动、受那段丢包影响；QUIC 是端到端跑完整个长距离，套在 TCP 节点里时每次重传都会卡住它。小火箭配置不变。
- **One command adds a new server** (#461). Servers page → "Make the command" (or `vps2vpn invite-server`) gives one line to paste on the new machine: it installs vps2vpn, finishes its own setup and joins this server by itself, over HTTPS pinned to this server's certificate. The invitation is valid for 24 hours, once. When this server cannot reach the new one yet (its cloud firewall), the new one lists the ports to open and keeps trying for 24 hours.
  **一行命令加新服务器**（#461）。「多服务器」页点「生成命令」（或 `vps2vpn invite-server`），把那一行粘贴到新机器上运行：装好 vps2vpn、自己完成设置并加入这台，走钉住本机证书的 HTTPS。命令 24 小时内有效、只能用一次。暂时连不上新服务器时（云防火墙），新服务器会列出要放行的端口，并在 24 小时内一直重试。
- **One press upgrades every server** (#458). "Upgrade all servers" in Health & upkeep (and Telegram `/upgrade`, `vps2vpn upgrade --all`, automatic upgrades) upgrades the main server first, then each joined server in turn; each backs itself up first, and the first one that fails stops the run so a bad release reaches no other server. Progress shows per server in the panel, and Telegram gets one message with the result.
  **一键升级全部服务器**（#458）。「体检与维护」里的「一键升级全部服务器」（还有 Telegram `/upgrade`、`vps2vpn upgrade --all`、自动升级）先升主服务器，再一台一台升子服务器；每台先自己备份，哪台没成功就停下，不会把有问题的版本带到其他服务器。面板里看得到每台的进度，结束后 Telegram 发一条结果。
- Telegram pairing in one tap: after pasting the bot token, "Open in Telegram and pair" opens the bot with the pairing code; pressing Start there connects the panel by itself (the `/bind` command still works).
  Telegram 一键配对：贴好机器人 token 后点「在 Telegram 中打开并配对」，在 Telegram 里点「开始」，面板自己连上（手动发 `/bind` 仍然可以）。
- **Upgrades check the proxies afterwards and roll back by themselves.** Each proxy that ran before an upgrade from the panel must run again within 2 minutes; if one does not, the snapshot taken before the upgrade (code and data) is put back and the upgrade counts as failed.
  **升级后检查代理，不正常自动回退。** 面板发起的升级装好后，升级前在跑的代理 2 分钟内都要重新跑起来；有一个没起来，就自动放回升级前的快照（程序和数据），这次升级算失败。
- Overview: the live traffic chart shows the last minutes right away when the page opens, from the server's history, instead of starting empty. / 总览：打开页面时「实时流量」图马上画出最近几分钟（取自服务器的记录），不再从空白开始。

## 0.2.58

- **Faster panel and subscriptions.** Subscriptions and the app's account check (`api/me`) are built from caches that are dropped whenever a setting, account or rule file changes; with an old panel's ~8,000 imported rules a request took about 270 ms and now about 2 ms. The admin pages are lighter and the charts draw again (#434, #436).
  **面板和订阅更快。** 订阅和软件的账号查询（`api/me`）改用缓存，设置、账号或规则文件一变就重建；导入了旧面板约 8000 条规则时，一次请求从约 270 毫秒降到约 2 毫秒。管理页面更轻，图表正常显示（#434、#436）。
- Shadowrocket: banks and payment sites get their real address (`always-real-ip`), as in the Clash file. / 小火箭：银行和支付网站拿真实地址（`always-real-ip`），和 Clash 配置一样。
- **A broad entry in the owner's own lists no longer overrides the built-in exceptions under it** (#426): with `cn` in the direct list (an old panel's import had it), Google's `.cn` names (Play Store downloads) still go through the proxy, and the same holds for the ad-list exceptions, banks and the AI services under a parent domain or a keyword. An entry that names the exception itself still wins.
  **自己名单里的大范围条目不再盖住内置例外**（#426）：直连名单里写了 `cn`（旧面板导入时带过来的），Google 的 `.cn` 域名（Play 商店下载）照样走代理；广告例外、银行、AI 服务被上级域名或关键词盖住时也一样。直接写了这个域名本身的条目仍然优先。
- **Chinese push and device-check SDKs (Getui, Umeng) are no longer blocked by the ad list**: bank apps' sign-in and face checks and app notifications need them. More of what AI sites load (Statsig, FunCaptcha, WorkOS, Segment, Datadog, LiveKit and others) and a few more AI services (Character.AI, Replicate, Suno, Runway) follow the AI group, as in the old panel.
  **国内推送和设备校验 SDK（个推、友盟）不再被广告名单拦截**：银行 App 登录、人脸核验和 App 推送要用。AI 网站要用的更多服务（Statsig、FunCaptcha、WorkOS、Segment、Datadog、LiveKit 等）和几个 AI 服务（Character.AI、Replicate、Suno、Runway）跟「AI」分组走，和旧面板一样。
- Tests: a corpus of common names checks that Clash, sing-box and Shadowrocket subscriptions route each the same way and as expected (#426).
  测试：一组常见域名在 Clash、sing-box、小火箭三种订阅里的去向必须一致且符合预期（#426）。
- **Routing fixes from comparing the old panel's rules with vps2vpn's** (12-06):
  - Chinese banks and payment (ICBC, CCB, Ping An, UnionPay, Alipay, Tenpay and others, 44 names) always go direct, are looked up by the Chinese resolver and get their real address, never a fake one; several are .com names that went through the proxy before. The owner's own lists still come first.
  - What AI sites load from other companies (sign-in, captchas, Stripe, Statsig, Sentry, Intercom, more Gemini names) and Anthropic's address ranges follow the AI group, so one session no longer leaves from two servers.
  - All of Windows Update and Office downloads go direct (`windowsupdate.com`, `update.microsoft.com`, `delivery.mp.microsoft.com`, `officecdn.microsoft.com`).
  - sing-box subscriptions write a run of names going to the same place as one rule.
  - `tools/legend_import.py` leaves out old rules vps2vpn's own rules already route the same way (checked against the server's rule files; `--keep-all-rules` keeps them), whole top-level domains like `cn`, and blocks of the built-in exceptions (Google Analytics and the like). An old template of ~7800 rules had put them all ahead of every built-in correction.
  **对比旧面板分流后的修正**（12-06）：
  - 国内银行和支付（工行、建行、平安、银联、支付宝、财付通等 44 个域名）一律直连，用国内 DNS 解析，拿真实 IP，不用虚拟 IP；其中好几个是 .com 域名，以前会走代理。自己的名单仍然优先。
  - AI 网站用到的第三方服务（登录、验证码、Stripe、Statsig、Sentry、Intercom、更多 Gemini 域名）和 Anthropic 的 IP 段都跟「AI」分组走，同一次使用不再从两台服务器出去。
  - Windows 更新和 Office 下载全部直连（`windowsupdate.com`、`update.microsoft.com`、`delivery.mp.microsoft.com`、`officecdn.microsoft.com`）。
  - sing-box 订阅里去向相同的连续域名合成一条规则。
  - `tools/legend_import.py` 不再导入和内置规则去向相同的旧规则（对照服务器上的规则文件判断；要全部保留加 `--keep-all-rules`），也不导入管整个顶级域（如 `cn`）的规则和拦截内置例外（Google Analytics 这类）的规则。旧模板约 7800 条规则以前全排在内置修正前面。
- **Clash: names of apps that dial addresses, and no IPv6 DNS answers.** The Clash file now sniffs connections made to a bare address (`parse-pure-ip`, `force-dns-mapping`), so an app that looked a name up itself still meets the name rules, and its DNS gives no IPv6 answers, so Chinese sites reached directly no longer wait for a poor home IPv6 first. Lines to IPv6 server addresses keep working. Both as in the old panel's files (comparison of 2026-12-06).
  **Clash：自己解析地址的软件也按域名分流；DNS 不再给 IPv6 地址。** Clash 配置会从直连 IP 的连接里读出域名（`parse-pure-ip`、`force-dns-mapping`），软件自己解析了地址也照样按域名规则走；DNS 不再返回 IPv6 地址，家里 IPv6 不好时直连国内网站不用先等 IPv6。走 IPv6 地址的线路照常可用。两项都和旧面板的配置一样（12-06 新旧分流对比）。
- **Certificate renewal goes through a local WARP proxy when Let's Encrypt can't be reached directly.** Some hosts have Let's Encrypt's API address filtered on the way out; renewal then failed every time. Now, when the direct try fails and Cloudflare WARP in proxy mode answers on this server (127.0.0.1:40000), the request goes through it; only certificate requests use it. New setting `acme_proxy`: `auto` (default), `direct`, or `http://host:port` for another proxy; `vps2vpn cert --proxy URL --save` tries one and keeps it (#403).
  **直连连不上 Let's Encrypt 时，证书续期改走本机 WARP 代理。** 有的机器出口挡住了 Let's Encrypt 的接口地址，续期次次失败。现在直连失败、而本机有代理模式的 Cloudflare WARP（127.0.0.1:40000）时，就经它申请，只有证书请求走它。新设置 `acme_proxy`：`auto`（默认）、`direct`，或别的代理 `http://地址:端口`；`vps2vpn cert --proxy 地址 --save` 试一次并保存（#403）。
- **Own routing lists take keywords and IP addresses.** Besides domains, a line can be an IP address or block (`203.0.113.0/24`, `2001:db8::/32`; it matches connections made straight to that address, no lookup for every name) or `keyword:word` (any name containing the word). A list with more than 100 addresses goes out as its own rule file, like long domain lists. `tools/legend_import.py` now carries an older panel's `DOMAIN-KEYWORD` and `IP-CIDR` rules over instead of dropping them, keeping their first-match order; `GEOIP` / `IP-ASN` rules are still left out (#407).
  **自定义名单能写关键词和 IP。** 除了域名，一行还可以写 IP 或 IP 段（`203.0.113.0/24`、`2001:db8::/32`，只管直接连这个 IP 的连接，不会为每个域名先查 IP），或者 `keyword:关键词`（域名里带这个词就算）。IP 超过 100 条时和长域名名单一样，单独做成规则文件下发。`tools/legend_import.py` 现在把旧面板的 `DOMAIN-KEYWORD` 和 `IP-CIDR` 规则照原来的先后顺序导进来，不再丢掉；`GEOIP`、`IP-ASN` 规则仍不导入（#407）。
- `tools/legend_import.py` can keep the old panel's own billing rate (`--rate 2`) and its admin address, user name and password (`--admin-path admin --admin-user NAME --admin-password-file FILE`), so the owner signs in where and as before. Accounts limited to some old nodes are listed with those nodes (#407).
  `tools/legend_import.py` 可以沿用旧面板这台服务器的计费倍率（`--rate 2`）和管理后台的地址、用户名、密码（`--admin-path admin --admin-user 用户名 --admin-password-file 文件`），管理员照旧地址、旧账号登录。以前只能用部分节点的账号，报告里会写出是哪几个节点（#407）。
- Servers set up before 0.2.57 keep their node names when they upgrade: flags in server names (new in 0.2.57) stay off there, because Clash apps (FlClash, Clash Verge...) remember the picked node by its name and would fall back to the default node. The owner can turn them on under Settings > Routing. The same holds for a backup from before 0.2.57 restored on a new server. New servers and servers already on 0.2.57 keep flags on.
  0.2.57 之前装的服务器升级后节点名不变：服务器名前的国旗（0.2.57 新增）在这些服务器上默认关，因为 FlClash、Clash Verge 等按名字记住选中的节点，名字一变就跳回默认节点。管理员可以在「分流」设置里打开。在新服务器上恢复 0.2.57 之前的备份也一样。新装的服务器和已经是 0.2.57 的服务器仍然默认打开。
- **The health check shows a failing certificate renewal.** Once renewal is due (3 days before an IP certificate runs out, 30 days for a domain) and the last try failed, the certificate row is red with the end date and the reason; it used to stay green until the last day, so a renewal that could not reach Let's Encrypt or port 80 went unnoticed (#403).
  **证书续期失败时，体检会标红。** 进入续期时段后（IP 证书到期前 3 天、域名证书前 30 天），只要上一次续期失败，「证书」一项就标红，写出到期日和原因。以前要到最后一天才变红，连不上 Let's Encrypt 或 80 端口不通的续期失败一直没人发现（#403）。
- **Subscriptions can look exactly like the old panel's** for a panel moved over: a `layout` in `legacy-compat.json` lists the old servers by label (flag, name, rate), with their IPv4 and IPv6 addresses (optionally IPv6 first) and relay entry points (another machine's port forward to a server). Lines then carry the old names (`<label> · Reality`, `Hysteria2`, `TUIC-v5-IPv4`, `Reality-IPv6`, `HY2-IPv6`, `TUIC-v5-IPv6`); in Clash, Proxy lists the servers only and each server is a hidden fallback group of its lines, as before; the Shadowrocket file gives Reality over IPv4 only, as the old one did. FlClash and Clash Verge keep the line a member picked, because the names do not change. Without a layout nothing changes (#402).
  **订阅可以和旧面板一模一样**（从别的面板迁过来时）：`legacy-compat.json` 里的 `layout` 按旧名字（国旗、名称、倍率）列出旧服务器，带 IPv4 和 IPv6 地址（可以 IPv6 优先）和中转入口（另一台机器转发到某台服务器的端口）。线路就用旧名字（`<名字> · Reality`、`Hysteria2`、`TUIC-v5-IPv4`、`Reality-IPv6`、`HY2-IPv6`、`TUIC-v5-IPv6`）；Clash 里「节点选择」只列服务器，每台服务器是一个隐藏的 fallback 组，和以前一样；小火箭文件只给 IPv4 的 Reality，也和以前一样。名字不变，FlClash、Clash Verge 里用户选的节点不会跳。没有 `layout` 就什么都不变（#402）。
- **`vps2vpn server-via <server> [127.0.0.1:PORT|off]`**: show or change the SSH forward an already joined server's panel is reached through (as `add-server --via`), so a server joined without opening its panel port in a cloud firewall keeps working without private code. The older form, a `tunnels` entry in `legacy-compat.json`, still works and the server's own setting wins over it. The health check has a row for these forwards: red, with the server's name, when one is not open (#402).
  **`vps2vpn server-via <服务器> [127.0.0.1:端口|off]`**：查看或修改已经加入的服务器经哪条 SSH 转发连它的面板（和 `add-server --via` 一样），不在云防火墙开面板端口的子服务器不用私有代码也能一直同步。旧写法（`legacy-compat.json` 里的 `tunnels`）照样有效，服务器自己的设置优先。体检多一行检查这些转发：哪条不通就标红并写出服务器名（#402）。
- **Moving over from another panel: old apps keep logging in.** Apps that still hold the old panel's subscription can log in the old way until they refresh once: Hysteria 2 with the bare password, TUIC with the old panel's own login per account, and Hysteria 2 / TUIC keep presenting the old certificate those apps pinned. It is driven by `/etc/vps2vpn/legacy-compat.json` (root only), which `tools/legend_import.py --compat-out` writes; without the file nothing changes. The health check shows a row while the file is there: what it allows, when the old certificate runs out (red within 30 days) and when an app last logged in the old way, so the owner can tell when to delete it. `tools/restore_local.py` restores a backup from the command line while the panel cannot be reached yet, or keeps a node's old Reality key and ports before it joins (#402).
  **从别的面板迁过来：旧软件照样能登录。** 还拿着旧面板订阅的软件，在更新一次订阅之前可以按旧方式登录：Hysteria 2 只发密码、TUIC 用旧面板给每个账号的账号密码，Hysteria 2 和 TUIC 继续出示旧软件钉住的那张旧证书。由 `/etc/vps2vpn/legacy-compat.json`（只有 root 能读）控制，`tools/legend_import.py --compat-out` 生成；没有这个文件就什么都不变。文件在的时候，体检里多一行：允许了哪些旧方式、旧证书哪天到期（30 天内到期标红）、最近一次旧方式登录是什么时候，管理员据此判断什么时候可以删掉它。`tools/restore_local.py` 在面板还打不开时从命令行恢复备份，或在子服务器加入前保留它原来的 Reality 密钥和端口（#402）。

## 0.2.57

0.2.56 was prepared but never tagged, so this is the first release since 0.2.55 and carries both sections: what is new since 0.2.56 was written up (below) and the 0.2.56 section after it (panel upgrades, Fix buttons, measured clock). A server on 0.2.55 or older upgrades once with the install command; from 0.2.57 on, upgrades can be done from the panel.
0.2.56 准备好了但没有单独发布，所以这是 0.2.55 之后的第一个正式版，包含下面两部分：0.2.56 写好之后新增的内容，以及后面 0.2.56 一节（面板一键升级、自动修复、时间实测）。0.2.55 及更早的服务器要运行一次安装命令升级，从 0.2.57 起就可以在面板里升级。

- **The subscription link opens the vps2vpn app by itself.** On Windows, opening the subscription link or the member center in a browser hands the subscription to the vps2vpn app without a click: the browser asks "Open vps2vpn?" (tick "Always allow" and later links go straight in), and the app offers to import it. Once per browser and subscription, remembered only when the browser's question or the app took the focus, so a PC without the app tries again next time; the "Open in the vps2vpn app" button and the download link stay. Not in WeChat/QQ's own browser. vps2vpn app 1.0.38 and later no longer import a subscription it already has a second time.
  **订阅链接自动打开 vps2vpn 客户端。** 在 Windows 上用浏览器打开订阅链接或会员中心，不用点击按钮就会自动把订阅交给 vps2vpn 客户端：浏览器先问「要打开 vps2vpn 吗」（勾选「始终允许」以后就直接跳转），客户端再问要不要导入。同一个浏览器、同一个订阅只自动跳一次；只有浏览器弹了询问或客户端真的打开了才记下来，没装客户端的电脑下次打开还会再试。「在 vps2vpn 客户端中打开」按钮和下载链接都还在。微信 / QQ 内置浏览器不跳。客户端 1.0.38 起，已经有的订阅不会再重复导入一份。
- **Lessons from moving an older panel's users onto vps2vpn (2026-12-05).**
  - Server names get their country's flag in front (where the server measured its own address to be), so "新加坡" and "新加坡2" are told apart at a glance in any app. A name that already has a flag keeps it; Settings > Routing can turn flags off.
  - New setting: with several servers, "Proxy" can list the servers only instead of every line of every server too (a short list in plain Clash / FlClash, like most subscriptions). Off by default, because the vps2vpn app marks single lines in that list.
  - New setting: "Auto" may also move to a server with a higher rate, after every cheaper one is down. Off by default.
  - A server's own group now picks its line by measurement (url-test with the usual tolerance) also without IPv6 copies: a fallback group kept members on Hysteria 2 while their network only slowed UDP down. "TCP first" still keeps the owner's order.
  - The owner's own domain lists: a list longer than 100 domains is no longer written into every subscription but served as a rule file the apps download (mihomo text, sing-box source, Shadowrocket list), at an address that changes with the list. An imported list of ~8000 domains made each subscription about 1 MB, every app's DNS policy thousands of entries long, and the panel rebuilt all of it for each api/me request.
  - `install.sh` sets `umask 022`: run from another root script with umask 077, the library folder came out root-only, the cores (running as vps2vpn) could not start and the lines stayed down.
  - Health check: a joined server that only serves the main server's accounts no longer shows the routing rules in red; apps take the rule files from the main server.
  - For a day after a server is added or removed, subscriptions ask apps to refresh hourly (Profile-Update-Interval), so plain apps show the new server within the hour instead of up to 12 hours later.
  - `vps2vpn add-server <join code> [--name] [--rate] [--via 127.0.0.1:PORT]` joins a server from the command line. `--via` reaches it through an SSH forward on this machine, so its panel port needs no opening in a cloud firewall.
  **从旧面板把用户迁到 vps2vpn 时发现的问题（2026-12-05）。**
  - 服务器名前面自动加国旗（按服务器自己测到的所在国家），「新加坡」「新加坡2」在任何软件里都一眼分得清。名字里已经有国旗的不再加；「分流」设置里可以关掉。
  - 新设置：多台服务器时，「节点选择」可以只列出各台服务器，不再把每台的每个节点都列一遍（普通 Clash / FlClash 里列表短得多，和多数订阅一样）。默认关，因为 vps2vpn 客户端会在这个列表里标出单个节点的推荐和状态。
  - 新设置：低倍率服务器都连不上时，「自动选择」也可以换到高倍率服务器。默认关。
  - 每台服务器自己的分组，没有 IPv6 节点时也改成按测速挑（url-test，带容差）：以前的 fallback 在网络只把 UDP 限速时，会一直停在 Hysteria 2 上。开了「TCP 优先」的仍按管理员的顺序。
  - 管理员自己的域名名单超过 100 条时，不再写进每份订阅，改成软件单独下载的规则文件（mihomo 文本、sing-box source、小火箭 list），地址随名单变化。导入的约 8000 条名单曾让每份订阅约 1 MB、软件的 DNS 策略几千条，面板每次处理 api/me 都要重算一遍。
  - `install.sh` 设 `umask 022`：被别的 root 脚本以 umask 077 调用时，程序目录变成只有 root 能进，内核（以 vps2vpn 用户运行）起不来，节点全断。
  - 体检：只服务主服务器账号的子服务器，不再把「分流规则」标红；软件是从主服务器下载规则文件的。
  - 加入或移除服务器后的一天内，订阅让软件每小时更新一次（Profile-Update-Interval），普通软件一小时内就能看到新服务器，不用等最长 12 小时。
  - 新命令 `vps2vpn add-server <加入码> [--name] [--rate] [--via 127.0.0.1:端口]`：在命令行加入服务器。`--via` 通过本机的 SSH 转发连接那台，它的面板端口不用在云防火墙里放行。
- **Feedback has its own page.** Members' feedback sat at the top of "Members & invites", mixed with invite codes and quota requests. It is now "Feedback" in the sidebar with its own count; open items come first. The Members badge counts only quota requests.
  **「用户反馈」单独一页。** 会员的反馈以前挤在「会员与邀请」最上面，和邀请码、流量申请混在一起。现在侧栏有单独的「用户反馈」，有自己的待处理数，待处理的排在前面；「会员与邀请」的数字只算流量申请。
- Sign-in cookies (admin panel and member centre) are stored in the database only as their SHA-256, so a copy of the database holds no cookie anyone could sign in with. Browsers already signed in stay signed in: their sessions are converted when the panel starts.
  面板和会员中心的登录凭据在数据库里只存 SHA-256，拿到数据库副本也没法用里面的东西登录。已经登录的浏览器不受影响：面板启动时会把旧的登录记录转换过来。
- **Backups and restores ask for the admin password again.** A backup holds the password hash, the 2FA secret and every key, and a restore replaces the admin's password and 2FA with the backup's: a signed-in browser alone (a stolen session cookie, a shared computer) could take the panel over for good, past 2FA. "Download backup" and "Restore from backup" now ask for the admin password first (on a new server, that server's own); wrong passwords count toward the sign-in limit. The daily backups, Telegram `/backup` and `vps2vpn backup` are unchanged.
  **下载备份、从备份恢复要再输一次管理员密码。** 备份里有密码哈希、两步验证密钥和所有密钥，恢复会把管理员密码和两步验证换成备份里的：以前只要浏览器是登录状态（登录凭据被偷、公用电脑没退出），就能永久接管面板，连两步验证都绕过。现在这两个按钮会先要管理员密码（在新服务器上恢复时输新服务器的）；输错次数和登录一起限制。每天的自动备份、Telegram `/backup` 和 `vps2vpn backup` 不变。
- **User details: "Add data" and "Extend".** To give one person more data this month the owner had to raise the plan for good or reset the usage (which also dropped this period's top-up). "Add data" adds GB for the current period only, like an approved request, and switches an account paused for its quota back on once it covers what was used; "Extend" adds days. A request waiting for that person shows at the top of their details with Approve and Decline. The bulk bar has "Add data" too.
  **用户详情里的「本期加流量」和「延期」。** 以前想给某个人这个月多一点流量，只能永久改套餐，或者清零流量（还会把这期已批的加量一起抹掉）。现在「本期加流量」和批准申请一样只管这一期，够用时会把因流量用完而停用的账号恢复；「延期」直接往后加天数。这个人有待批的流量申请时，详情顶部直接显示，可以当场批准或拒绝。批量操作也有「本期加流量」。
- **Approve requests from Telegram.** The alert for a request now has the member's reason, how much they used, and Approve / Decline buttons (only for the owner's own chat; a second press changes nothing).
  **在 Telegram 里批准流量申请。** 申请通知带上会员写的理由和已用流量，下面有「批准」「拒绝」按钮（只认管理员自己的私聊；重复点击不会重复加）。
- Telegram alerts are in the panel's language instead of English and Chinese joined in one message.
  Telegram 告警按面板语言只发一种，不再中英文拼在一条里。
- Member center: "Left" is what the account can still use (quota minus used), the same number the apps show. It used to take the share held by unused invite codes off again, so used + left did not add up and the page showed less than the app. The invite panel now explains that share. "No device online" replaces "not connected".
  会员中心：「剩余」改成「总额度 − 已用」，和客户端显示的一致。以前还会再减去没用的邀请码预留的额度，已用加剩余对不上总额度，也比客户端少。预留的部分改在「邀请朋友」里说明。「当前未连接」改成「暂无设备在线」。
- A joined server's Users page names the accounts that are its own (made by its setup wizard or added there), says the main server neither sees nor bills them, and offers to delete them.
  子服务器的「用户」页会列出它自己的账号（设置向导建的，或在那台上加的），说明主服务器看不到它们、流量不计入，并可以一键删除。
- `api/me` has `features.requests`: whether the member may ask for more data on the member page, so the app can point there when the account runs out.
  `api/me` 新增 `features.requests`：会员能不能在会员中心申请加流量，客户端在流量用完时据此给出入口。
- With several servers, "Auto" and the AI group no longer switch servers by speed: they stay on the current server and move to the next one only when it stops answering (HISTORY R-13), in Clash, sing-box and Shadowrocket. Another server means another exit address, and sites such as Claude, ChatGPT, banks and sign-ins saw it change whenever the evening's jitter made another server look a little faster. Inside one server lines still switch freely. The AI group, which used to stay on its server even when that server was down, now moves to the next best one; in sing-box apps it can no longer be picked by hand (the "Proxy" group can). sing-box's "Auto" now picks among servers like the other formats, not among every single line.
  多台服务器时，「自动选择」和「AI 分组」不再按测速在服务器之间换：一直用当前这台，只有它连不上了才换下一台（HISTORY R-13），Clash、sing-box、小火箭都一样。换服务器就是换出口 IP，以前晚高峰延迟一抖就可能换，Claude、ChatGPT、银行和各种登录会看到 IP 来回变。同一台服务器里的线路照样自动挑。AI 分组以前固定在一台上，那台整个挂了也不换，现在会换到下一台最适合 AI 的；sing-box 系的软件里 AI 分组不能再手动选（「节点选择」可以）。sing-box 的「自动选择」改成和其他格式一样按服务器挑，不再在每条线路之间挑。
- **A failed upgrade explains itself better.** When the new panel does not start and the previous version is put back, the installer's log shows only that start's panel log (it used to include older runs), and the message now says plainly that the database was not rolled back and how to roll it back too. Checked on a real server: a panel upgrade and a deliberately broken one (rolled back by itself and reported on the panel). The maintenance page now shows the installer's own reason next to its exit status (e.g. "installer exit status 1: the new version failed to start, so the previous version was restored").
  **升级失败的说明更清楚。** 新面板起不来、自动换回旧版本时，安装日志里只显示这一次启动的面板日志（以前会混进更早的记录）；提示也直接写明数据库没有回滚，以及要一起回滚该怎么做。已在真实服务器上验证：面板一键升级，以及故意做坏的版本会自动回滚并在面板上报告。面板「体检与维护」里的失败原因除了退出码，也写上安装脚本自己给出的原因（比如「新版本没能启动，已换回旧版本」的英文原句）。
- **Upgrades no longer cut everyone off.** An upgrade used to restart all three cores at the end, so everyone online lost their connection even when nothing they use had changed. Now only a core whose program, systemd unit or generated config changed restarts (and any core that is down). A new certificate or new network tuning during the upgrade, a repair reinstall (the health check's "reinstall") and reinstalling the same version still restart everything. `vps2vpn apply --restart xray,tuic` restarts the named cores together with whatever changed.
  **升级不再把所有人断开。** 以前每次升级最后都会重启三个内核，在线的人全部断一下，哪怕他们用的东西根本没变。现在只重启程序、systemd 服务文件或生成的配置有变化的内核（以及没在运行的内核）。升级时换了证书或网络调优、体检里的「重装」修复、重装同一版本，仍然全部重启。新增 `vps2vpn apply --restart xray,tuic`：除了有变化的，再额外重启指定的内核。
- **Panel upgrades check a signature.** The release workflow signs each source tarball with the server release key (Ed25519, a repository secret) and attaches `vps2vpn-<tag>.tar.gz.sig`. Upgrades from the panel, Telegram `/upgrade`, `vps2vpn upgrade`, automatic upgrades and upgrades asked for by the main server install a release only when that signature matches the key built into the running panel, on top of the SHA256 check; a release without its signed tarball is not offered until it has one. The client's update key is not used for this.
  **面板升级要验签名。** 发版 workflow 用服务端发布密钥（Ed25519，存在仓库 Secret 里）给源码包签名，附上 `vps2vpn-<tag>.tar.gz.sig`。面板一键升级、Telegram `/upgrade`、`vps2vpn upgrade`、自动升级和主服务器让子服务器升级，除了核对 SHA256，还要签名对得上面板里内置的公钥才安装；还没附上签名包的版本先不提示升级。客户端的更新密钥不用在这里。
- **Import links for self-signed servers carry the certificate pin.** Without a trusted certificate the subscription link is plain `http://`, so a man in the middle could swap the subscription and the pin it carries on first use. The vps2vpn app's import link (panel, member center, landing page, `vps2vpn info`) now also carries `pin` and `https_url`, so an app that knows them fetches over HTTPS and trusts only that certificate. Older apps ignore both and behave as before; links with a trusted certificate are unchanged.
  **自签名证书的服务器，导入链接带上证书指纹。** 没有受信任证书时订阅链接是明文 `http://`，第一次导入时中间人可以把订阅连同里面的指纹一起换掉。现在给 vps2vpn 客户端的导入链接（面板、会员中心、落地页、`vps2vpn info`）多带 `pin` 和 `https_url`，认识它们的客户端改用 HTTPS 下载，只认这一张证书。老客户端忽略这两个参数，行为不变；有受信任证书时链接不变。
- **TUIC restarts no longer drop someone who is connecting.** A new TUIC account waits for a moment nobody is on TUIC before sing-box restarts (#355). One reading could miss a connection being opened, so a restart could still cut someone off (#384). Now a connection the 2-second sampler saw in the last 30 s also counts; the 10-minute upper limit is unchanged.
  **TUIC 重启不再断掉正在连接的人。** 新加的 TUIC 账号要等到没人用 TUIC 时才重启 sing-box（#355），但只看一次可能漏掉刚开始建立的连接，重启还是会把人断开（#384）。现在过去 30 秒内每 2 秒一次的采样里看到过连接，也算有人在用；最多等 10 分钟不变。
- **Joined servers are synced at the same time.** One joined server that did not answer used to hold every server after it for up to 15 s each; now up to 8 are asked at once. Answers are still applied one by one, in list order.
  **多服务器同时同步。** 以前一台子服务器连不上，后面每一台都要多等最多 15 秒；现在最多 8 台同时问，结果仍按列表顺序逐台处理。
- **Services keep restarting after a burst of crashes.** systemd stops restarting a service that failed 5 times in 10 s; the panel and the three cores now never give up (the panel's health check still reports it). The panel's memory: `MALLOC_ARENA_MAX=2` keeps glibc from holding a heap per request thread on small servers.
  **服务连续崩溃后也会一直自动重启。** systemd 默认 10 秒内失败 5 次就不再重启；现在面板和三个内核都不会放弃（体检照样会报）。面板设了 `MALLOC_ARENA_MAX=2`，小内存服务器上不会每个请求线程各占一块堆内存。
- **Daily database housekeeping.** Daily traffic rows older than 800 days are removed (the charts show at most 400), and SQLite refreshes its query statistics once a day.
  **数据库每天整理一次。** 删掉 800 天以前的每日流量记录（图表最多显示 400 天），并让 SQLite 每天更新一次查询统计。
- **Container VPSes (Proxmox LXC, OpenVZ).** Where systemd cannot give a service its own mount namespace, every vps2vpn service used to fail with 226/NAMESPACE and the install stopped at "panel failed to start". The installer now tries a sandboxed throwaway service first and, only when that sandbox is what fails, writes the units without those lines (they still run as an unprivileged user with dropped capabilities). A system whose systemd is installed but not running (a container or WSL started without it) stops at once with what to do.
  **容器类 VPS（Proxmox LXC、OpenVZ）。** 有的容器不允许 systemd 给服务建独立的文件系统视图，以前所有 vps2vpn 服务都会报 226/NAMESPACE，安装停在「面板没能启动」。现在安装脚本先用一个临时服务试一下，只有确实是这部分隔离不被支持时，才去掉这几行（服务仍以普通用户、最小权限运行）。装了 systemd 却没在运行的系统（没用 systemd 启动的容器或 WSL）会一开始就说明原因。
- **nftables firewalls.** A firewall written for nftables itself (policy drop, or a final catch-all reject) kept every vps2vpn port closed, because only ufw, firewalld and iptables were handled. Tagged accept rules now go after the owner's own rules (banned addresses still win), are put back at every panel start and are removed by the uninstaller. fail2ban / CrowdSec tables are left alone.
  **nftables 防火墙。** 直接用 nftables 写的防火墙（默认丢弃，或最后一条全部拒绝）以前会挡住 vps2vpn 的所有端口，因为只处理了 ufw、firewalld 和 iptables。现在会在主人自己的规则之后加上带标记的放行规则（封禁的地址照样被挡），面板每次启动都会补上，卸载时删除。fail2ban、CrowdSec 的表不动。
- Arch: packages are installed with `pacman -Syu` (a bare `-Sy` is the partial upgrade Arch does not support). The install test now also runs on Debian 13, Ubuntu 26.04, AlmaLinux 10, Fedora 43, openSUSE Leap 15.6 and Arch, and the unit tests on Python 3.14.
  Arch 上改用 `pacman -Syu` 安装软件包（只 `-Sy` 属于 Arch 不支持的局部升级）。安装测试新增 Debian 13、Ubuntu 26.04、AlmaLinux 10、Fedora 43、openSUSE Leap 15.6 和 Arch，单元测试新增 Python 3.14。

## 0.2.56 (not released on its own: shipped in 0.2.57)

- **Upgrade from the panel.** The panel checks GitHub twice a day for a new release, shows it on the overview and tells you on Telegram once per version. Health & upkeep → Version & upgrades → "Upgrade to X": the release tarball is checked against its SHA256 like the one-line installer does, a backup is made, and install.sh runs in its own systemd unit (so it outlives the panel it restarts); a new version that does not start is rolled back by install.sh as before. The result (with the installer's log when it failed) shows on the page and on Telegram. Optional "Automatic upgrades" install new releases in the day's quietest hour, measured from the last day's traffic; a version that failed once is not retried by itself. Also `/upgrade` on Telegram and `vps2vpn upgrade`.
  **面板里一键升级。** 面板每天两次查 GitHub 有没有新版本，有就在总览页提示，Telegram 每个版本提醒一次。「体检与维护」→「版本与升级」→「一键升级到 X」：和一键安装命令一样核对 SHA256、先备份，再在单独的 systemd 服务里运行安装脚本（面板重启时它不会被一起停掉）；新版本起不来照旧自动退回旧版本。结果显示在页面上（失败时带安装日志），也发到 Telegram。可选「自动升级」：在每天最空闲的那个小时自动装（按最近一天的流量实测，不是写死的时间），同一个版本失败过就不再自动重试。Telegram 里也可以发 `/upgrade`，服务器上可以运行 `vps2vpn upgrade`。
- **Upgrade joined servers from the main panel.** On the Servers page a joined server older than the newest release has "Upgrade to X". The main server only asks in its next syncs (for an hour); the joined server installs the newest official release from GitHub itself, with the same checks and rollback, once per version (a failed one is shown and not retried by itself). Joined servers on older versions say to run the install command there once.
  **在主面板升级子服务器。** 「多服务器」页上版本旧的子服务器旁边有「升级到 X」。主服务器只是在接下来一小时的同步里提出请求，子服务器自己从 GitHub 下载最新正式版安装，校验和回滚都一样，每个版本只试一次（失败会显示出来，不会自己反复重试）。更旧的子服务器会提示先在那台上运行一次安装命令。
- **"Fix" in the health check.** Each problem the server can repair by itself has a Fix button, and "Fix all" does them together: restart a core, rewrite port hopping / the egress filter, pick the fastest camouflage site again (with a warning that apps must refresh), retry the certificate, turn on network tuning, set the clock, refresh routing rules, clean old logs and package downloads off a full disk, reinstall the current version (wrong core version, speed limits not marked). The check runs again afterwards. Telegram `/fix` and `vps2vpn fix` do the same (without the reinstall and the new camouflage site unless `--all`).
  **体检里的「自动修复」。** 能自己修的问题旁边都有「自动修复」按钮，「一键修复」一次全修：重启内核、重写端口跳跃和内网保护规则、重新挑最快的伪装网站（会提示大家要更新订阅）、重新申请证书、打开网络调优、校准时间、更新分流规则、磁盘满时清理旧日志和安装包缓存、重装当前版本（内核版本不对、限速标记不了时）。修完自动重新体检。Telegram `/fix` 和 `vps2vpn fix` 也一样（重装和换伪装网站要加 `--all`）。
- **The clock is measured, not assumed.** The health check compares the server's clock with Cloudflare's to the millisecond instead of only reading the NTP flag, and says how many seconds it is off. Every 6 hours the panel measures it and, when it is more than 10 s off, turns NTP on; if that does not help (NTP blocked by the provider), it sets the clock to the measured time once. A wrong clock breaks two-step sign-in codes and TLS.
  **时间改成实测。** 体检不再只看 NTP 开没开，而是和 Cloudflare 的时间比到毫秒，直接写差了几秒。面板每 6 小时测一次，差 10 秒以上就打开 NTP；还不行（云厂商挡了 NTP），就按实测时间拨正一次。时间不准会让两步验证码对不上、TLS 出错。

- Invite codes are honoured first come, first served: a member with several unused codes who used a little more than the 1 GB they kept had *every* code turned void at once, even one their quota still had room for. Now the first friend to sign up gets their share while the quota holds it, and only the codes left over become void (#373).
  邀请码先到先得：成员手上有几张没用的邀请码、自己用掉的流量超过了保留的 1 GB 时，以前所有邀请码会一起失效，哪怕额度还够其中一张。现在先来注册的朋友只要额度还装得下就能拿到，只有剩下装不下的才失效（#373）。
- An inviter paused for a few minutes for too many devices no longer makes their invite codes void: a friend signing up in those minutes is accepted (#374).
  邀请人因为设备超限被暂停几分钟时，他的邀请码不再显示失效，朋友这时注册也能成功（#374）。
- Settings refuse a Reality port that the panel's own helpers use on the server (10085–10088 by default, which stopped Xray or Hysteria from starting), and TCP 80 while certificates come from Let's Encrypt (every renewal needs that port for a few seconds; an IP certificate ran out within a week). With self-signed certificates TCP 80 is allowed (#375).
  设置里不再接受 Reality 用服务器内部程序占用的端口（默认 10085–10088，以前会让 Xray 或 Hysteria 起不来），证书用 Let's Encrypt 时也不接受 TCP 80（每次续期都要用几秒这个端口，IP 证书一周内就会过期）。证书改成自签名时可以用 80（#375）。

- The daily backup is written once a day: a panel restart later that day (an upgrade, a reboot) used to overwrite it with what came after and send Telegram another copy. `vps2vpn backup` now writes a file of its own (`vps2vpn-YYYYMMDD-HHMMSS.json`) that no daily run replaces; the last 14 of each kind are kept.
  每天的自动备份每天只写一次：以前同一天面板一重启（升级、重启服务器）就会用重启后的数据覆盖当天的备份，还会再往 Telegram 发一份。`vps2vpn backup` 现在单独写一个文件（`vps2vpn-日期-时间.json`），不会被自动备份覆盖；两种各保留最近 14 份。
- `vps2vpn disable-2fa` turns two-step sign-in off for a lost authenticator phone (and signs every browser out), instead of a hand-typed Python line.
  新增 `vps2vpn disable-2fa`：丢了验证器手机时关掉两步验证（所有浏览器退出登录），不用再手敲一行 Python。
- An account paused by the quota pass now shows why it is paused *now*: an expired account given a new date while out of quota says "quota used up" (it used to keep saying "expired"), and a quota-paused account that expires says "expired" after its monthly reset (it used to keep saying "quota used up", so the member asked for data that could not help).
  自动暂停的账号显示当前的原因：到期后改了日期但流量已用完，显示「流量已用完」（以前一直显示「已到期」）；流量用完后又到期的账号，月重置后显示「已到期」（以前一直显示「流量已用完」，成员会去申请流量，批了也没用）。
- The "expires on" notice in the apps and the VPS renewal reminders use the panel's time zone (Settings), like the rest of the panel.
  客户端里的「X 天后到期（日期）」提示和服务器续费提醒按面板设置的时区算日期，和面板其他地方一致。
- A negative quota (account form, bulk "set quota") is refused instead of being stored as 0, which means unlimited.
  负数流量上限（账号表单、批量设置额度）直接拒绝，不再被存成 0（不限量）。
- An account registered with a member's invite code takes the member's device limit, as it already took the member's servers and speed limits.
  用成员邀请码注册的账号继承邀请人的同时在线设备上限（和已经继承的服务器、限速一样）。
- Pausing or deleting one account (quota, expiry, device limit, a new link) no longer restarts Xray: the account is taken out of the running core and only its own connections are closed, so nobody else on Reality is cut off. If that cannot be confirmed, Xray restarts as before.
  停用或删除一个账号（流量用完、到期、设备超限暂停、换链接）不再重启 Xray：只把这个账号从运行中的核心里拿掉，只断它自己的连接，其他人的 Reality 连接不受影响。确认不了时才和以前一样重启。
- Reality clients on IPv6 are counted for the device limit and the shared-link check (their addresses were skipped).
  用 IPv6 连 Reality 的设备现在计入设备上限和「链接外传」检查（以前漏掉了）。
- Clash: a Chinese site that is in no domain list goes direct when it resolves to a Chinese address, instead of going out through the proxy and back (#353). The lookup goes to the remote resolver through the proxy, as before for unknown names.
  Clash：不在任何域名列表里的国内网站，解析到国内 IP 就直连，不再绕到 VPS 再绕回来（#353）。这次解析照旧走代理、用国外 DNS。
- A server that offers IPv6 entries lets the app measure whether its IPv4 or IPv6 lines are faster (url-test, Clash and Shadowrocket; sing-box already did), instead of always using IPv4 first: some carriers send IPv4 the long way round (seen: China Mobile to Singapore through Los Angeles, about 200 ms against 95 ms over IPv6). No setting to turn; servers without IPv6 entries keep their fixed line order.
  开了 IPv6 节点的服务器，由客户端自己测 IPv4 和 IPv6 哪条快就用哪条（Clash、小火箭改成按测速；sing-box 本来就是），不再总是先用 IPv4。有的运营商走 IPv4 会绕远路（实测移动到新加坡经洛杉矶约 200 ms，IPv6 约 95 ms）。不需要手动设置；没开 IPv6 节点的服务器线路顺序不变。
- When the encrypted DNS resolver Hysteria and TUIC use on the server stops answering, they are switched to another one within 5 minutes (or to the system resolver, and back once one answers). Before, every HY2/TUIC lookup kept failing until some unrelated change rewrote their configs (#357).
  服务器上 Hysteria 和 TUIC 用的加密 DNS 不响应时，5 分钟内自动换到另一个（都不行就用系统 DNS，恢复后再换回来）。以前要等到别的改动重写配置才会换，期间 HY2/TUIC 用户打不开任何网站（#357）。
- Microsoft 365 (Office, Outlook, Teams, work OneDrive on SharePoint, Microsoft sign-in) and iCloud go direct in every subscription format. They are reachable from China and have servers there; through the proxy, mail, meetings and sync crossed the ocean twice. Personal OneDrive (often unreachable from China) stays on the proxy. To keep one of them on the proxy, add it to the panel's proxy list, which comes first.
  Microsoft 365（Office、Outlook、Teams、SharePoint 上的工作版 OneDrive、微软账号登录）和 iCloud 在所有订阅格式里改为直连。它们在国内能直接访问、国内有服务器，以前走代理，邮件、会议、同步要出国再回来。个人版 OneDrive 国内常连不上，继续走代理。想让其中某个继续走代理，把它加到面板的「走代理」列表里，这个列表优先。
- Putting an account on a speed limit, or taking it off (including the slow-down when its quota runs out), no longer restarts Xray or TUIC (#355). Xray gets the account's limited outbound and rule through its API and only that account's connections are reset; TUIC marks every account where limits work, so a limit change only touches the kernel's classes. If Xray does not confirm the change, it restarts as before (servers upgraded from 0.2.55 restart Xray once, to turn its routing API on).
  给账号加限速或取消限速（包括流量用完后的降速）不再重启 Xray 和 TUIC（#355）。Xray 通过接口加上或去掉这个账号的限速出口和路由规则，只断这个账号自己的连接；能限速的服务器上 TUIC 给每个账号都打标记，改限速只动内核里的限速规则。Xray 确认不了时和以前一样重启（从 0.2.55 升级后 Xray 会重启一次，打开路由接口）。
- New or restored accounts (including the end of a device-limit pause) no longer restart TUIC straight away (#355): the restart waits until nobody has a TUIC connection open, and at most 10 minutes, so several new accounts share one restart. Meanwhile the new account's apps use Reality or Hysteria 2. Pausing or deleting an account still restarts TUIC at once (sing-box cannot drop one account while it runs), and that restart also loads the waiting accounts.
  新建或恢复账号（包括设备超限暂停结束）不再马上重启 TUIC（#355）：等到没有人连着 TUIC 时再重启，最多等 10 分钟，几个新账号合并成一次重启。这期间新账号的客户端用 Reality 或 Hysteria 2。停用或删除账号仍然马上重启 TUIC（sing-box 运行中没法只踢一个账号），这次重启也会顺带加载在等的新账号。
- sing-box subscriptions (Hiddify, sing-box, Karing) answer foreign names with a fake address, like Clash's fake-ip (#356): the app connects at once and the server looks the name up, instead of a lookup through the tunnel first (one round trip to the VPS, 150–300 ms from China, for each new foreign name). Names in the Chinese lists still get real answers from the Chinese resolver; a name in no list is looked up through the proxy only when it gets to the last rule, so an unknown Chinese site still goes direct (#353). Fake addresses are kept across app restarts.
  sing-box 订阅（Hiddify、sing-box、Karing）对国外域名回假 IP，和 Clash 的 fake-ip 一样（#356）：应用直接连，由服务器去解析，不用先经隧道查一次 DNS（每个新国外域名省一个到 VPS 的往返，国内约 150–300 ms）。国内列表里的域名照旧用国内 DNS 拿真实 IP；不在任何列表里的域名，走到最后一条规则时才经代理查询，未知的国内网站照旧直连（#353）。假 IP 在应用重启后保留。
- An account's device limit counts its devices on every server (#351). Joined servers now report in each sync who is online there; the main server adds that to its own count (one address counts once, wherever it connects) and pauses the account everywhere when it is over its limit. Before, only the main server's devices counted, and an account that used only joined servers had no limit at all. A joined server that has not been upgraded reports nothing (counted as nobody online there).
  账号的「同时在线设备上限」按所有服务器一起算（#351）。子服务器每次同步时报告谁在线，主服务器加到自己的统计里（同一个地址不管连哪台都只算一次），超限就在所有服务器上暂停。以前只算主服务器上的设备，只用子服务器的账号完全不受限制。没升级的子服务器不报告（按没人在线算）。

- When the owner changes an account's servers, speed limit, slow-down speed or device limit, the accounts carved from its quota through invite codes follow, all the way down, as they would have at sign-up; one the owner set apart by hand keeps its own value (#360). Before, tightening a member left the accounts it had invited with the old, looser limits.
  管理员改了一个账号的可用服务器、限速、降速速度或设备上限，用它的邀请码分出去的账号（以及再往下分出去的）一起改，和注册时继承的一样；管理员单独给某个下级设过的值不动（#360）。以前收紧一个成员后，他邀请的账号还是旧的宽松限制。
- Lowering the quota of an invited account below what it took from its inviter (or making it unlimited) gives the inviter the rest back; raising it changes nothing for the inviter (#361). Before, the inviter kept being charged the old share.
  把被邀请账号的额度降到比当初分出的还少（或改成不限），邀请人拿回多出来的部分；调高不影响邀请人（#361）。以前邀请人一直按原来的份额被扣。
- Telegram: accounts that end together with the account that invited them are named in its expiry reminder instead of one message each; and after a top-up is approved (or the quota raised), running out again is reported again, even the same day (#362).
  Telegram：和邀请人同一天到期的被邀请账号，写进邀请人那条到期提醒里，不再一人一条；批准加流量（或调高额度）后又用完，当天也会再提醒一次（#362）。

- Member page: a paused or expired account, or one with less than 0.1 GB left to share, sees why it cannot create an invite code instead of a form that could only fail.
  成员页：账号停用、到期，或可分出的额度不足 0.1 GB 时，直接说明为什么不能生成邀请码，不再显示一个提交了只会报错的表单。

- Firewall: ports the panel opens in ufw or firewalld are now its own (ufw rules tagged `vps2vpn`, a firewalld service `vps2vpn`), so a port a line moved away from is closed again and uninstalling removes them; ports the owner allowed are never touched. Restoring a backup opens the backup's ports on this server too (#364).
  防火墙：面板在 ufw / firewalld 里开的端口现在带自己的标记（ufw 规则注释 `vps2vpn`，firewalld 用单独的 `vps2vpn` 服务），换端口后旧端口会关掉，卸载时也会删掉；管理员自己放行的端口不动。恢复备份时也会在这台服务器上放行备份里的端口（#364）。

- A paused account's subscription asks apps to refresh it every hour instead of every 12 hours, so after a top-up, the monthly reset or a new date the member's apps get their lines back within an hour without a manual refresh. A device pause tells the member it ends by itself instead of "contact the admin" (#366).
  停用中的账号，订阅里让客户端每小时更新一次（以前和正常账号一样 12 小时），批准加流量、月重置或延期后，成员的软件一小时内就能恢复线路，不用手动更新订阅。设备超限暂停时提示「几分钟后自动恢复」，不再写「请联系管理员」（#366）。

- The speed test on Python 3.8 (Ubuntu 20.04) no longer reports the download's last request, timed out right at the end of the measurement, as an error.
  测速：在 Python 3.8（Ubuntu 20.04）上，下载测速最后一个请求正好在结束时超时，不再被当成测速出错。

## 0.2.55

- The cores can no longer open connections to private or special addresses (kernel rule `inet vps2vpn_egress`, loaded at boot, shown in `vps2vpn doctor`), so a camouflage domain that later resolves to an internal address cannot be used to reach it (#313).
  核心进程不能再连内网和特殊地址（内核规则 `inet vps2vpn_egress`，开机加载，`vps2vpn doctor` 里能看到），伪装域名之后解析到内网也碰不到内网（#313）。

- Hysteria no longer restarts when an account changes: it asks the panel who may log in (loopback only), and a stopped account's connections are closed through Hysteria's kick. A restart used to stall every HY2 user for about 30 s (#222).
  改账号不再重启 Hysteria：它向面板（只听本机）查询谁能登录，停用账号的连接用 Hysteria 的 kick 断开。以前每次重启会让所有 HY2 用户卡住约 30 秒（#222）。
- Quota enforcement decides on fresh rows in one transaction (#172); an empty network sample no longer double-counts server traffic (#202).
  配额调度在一个事务里按最新数据决定（#172）；空的网卡样本不再让服务器月流量重复累计（#202）。
- Restore checks backups more strictly: true/false in number fields, unusable member password hashes, names differing only in case, broken invite trees, orphan requests, unusable invite codes (#319 #322 #324 #325 #327 #328 #332 #335).
  恢复备份校验更严：数字字段里的 true/false、无效会员密码哈希、只差大小写的重名、坏的邀请树、孤儿申请、无法兑换的邀请码。
- Members: invite-tree fixes for lifetime propagation, reparenting on delete, voided codes, bulk rotate, the admin invite list and request queue (#280 #301 #308–#311 #321 #323 #330).
  会员：有效期向下传播、删号后改挂、作废邀请码、批量换链接、管理员邀请码列表和申请队列。
- Security: 2FA replay is blocked across restarts (#307); speed-limit marks never collide (#291); kick memory is bounded without dropping live retries (#294 #317).
  安全：2FA 验证码重启后也不能重放（#307）；限速标记不会撞车（#291）；硬踢记录有上限且不丢有效重试（#294 #317）。
- Multi-server billing: settlements are acknowledged only after the bill is written, the main server remembers billed settlements so a restore keeps a node's unconfirmed ones without billing twice, and no settlement is silently dropped (#277 #278 #281 #282 #285 #287 #290 #302 #304 #316).
  多服务器计费：入账成功才确认尾账；主服务器记住已入账的尾账，恢复备份时保留子节点没确认的尾账且不重复计费；尾账不再被静默丢弃。
- Every outbound request (rules, certificates, Telegram, client updates, AI check, public IP, core APIs, DoH, REALITY target probe) has one total time limit and a size cap, so a slow peer cannot stall the scheduler (#284 #292 #293 #295–#300 #303 #331 #338).
  所有对外请求（规则、证书、Telegram、客户端更新、AI 体检、公网 IP、核心接口、DoH、REALITY 目标探测）都有总时限和大小上限，慢速对端卡不住调度。
- Security: Xray drops private addresses from DNS answers (#314); admin writes re-check the session after the body arrives (#289); usage is kept when a core's reply is lost after its reset (#286); feedback read receipts carry the reply version (#329, `features.feedback_seen_versions`).
  安全：Xray 丢弃解析到内网的 DNS 结果；管理员写操作读完请求体后再查登录；核心回包丢失不少算流量；反馈已读回执带回复版本。
- Monitor uses the last 24 h, a true median and every DNS address; bulk extend/delete no longer depend on order; backups share a 64 MiB limit with restore (#279 #305 #306 #312 #315 #320 #326 #333).
  监控只算最近 24 小时、中位数算对、多个 IP 逐个试；批量续期和删除与顺序无关；备份和恢复统一 64 MiB 上限。
- Misc: write_atomic fd leak (#343), benchmark inputs and ports (#334 #336 #342), deployer records folder permissions (#341), maintenance end time and DST (#339 #340), client mirror cleanup (#337).
  其他：write_atomic 句柄泄漏、测速工具输入和端口、部署器记录目录权限、维护结束时间和夏令时、客户端镜像清理。

## 0.2.54

Fixes from the rest of the outside review issues and a second security review: logins, installs and upgrades, firewalls, cores, scheduled jobs, subscriptions and the client folder. The panel looks the same, apart from protocol headings and buttons that now wrap on narrow screens.
按剩下的外部审查 issue 和第二轮安全审查修了一批问题：登录、安装和升级、防火墙、核心、定时任务、订阅和客户端文件夹。面板外观不变，只是窄屏上协议标题和按钮会换行。

- Logins: failed logins are also limited per IPv6 /48, per member name and across all admin logins; a password set through a member's link is cleared when that link is rotated. The member page no longer shows full online IP addresses.
  登录：登录失败次数还按 IPv6 /48、按会员名、按所有管理员登录合计限制；通过会员链接设的密码在换链接时清掉。会员页不再显示完整的在线 IP。
- Installs and upgrades: Xray and Hysteria downloads are checked against pinned hashes; installing unverified panel code needs `V2V_ALLOW_UNVERIFIED=1`; an older version is not installed over a newer one by accident; the install keeps going if the SSH connection drops; a rollback is reported only after the old code runs again; `restore.sh` checks the snapshot before stopping the panel (#220); interrupted `dpkg` runs are repaired first.
  安装和升级：Xray、Hysteria 下载后按固定的哈希核对；安装没校验过的面板代码要设 `V2V_ALLOW_UNVERIFIED=1`；不会误把旧版本装到新版本上；SSH 断开后安装继续进行；只有旧代码重新跑起来后才报告「已回滚」；`restore.sh` 先检查快照再停面板（#220）；先修复中断过的 `dpkg`。
- Firewall: the panel's iptables rules are placed in front of existing REJECT/DROP rules, restored at start and removed at uninstall; changing a port reports ufw and firewalld failures (#208).
  防火墙：面板的 iptables 放行规则放在已有的 REJECT/DROP 前面，启动时恢复、卸载时删除；改端口时 ufw、firewalld 出错会报出来（#208）。
- Cores and the watchdog: restarts owed after an interrupted apply are saved before each config is written (#218); traffic counters from before a restore are dropped until each core restarts (#224); restarts of the same core take turns, port hopping is retried and a changed certificate is noticed (#181, #214–#216); TUIC exports follow the server's early-data setting.
  核心和看门狗：中断后欠下的重启在写每份配置之前就记下（#218）；恢复备份前的流量计数在核心重启前不再计入（#224）；同一核心的重启排队进行，端口跳跃失败会重试，证书变了会发现（#181、#214–#216）；TUIC 导出和服务端的 early-data 设置一致。
- Scheduled jobs and notices: failed Telegram backups, line reports and abuse notices are retried without duplicates (#201, #209, #192); expiry reminders use the panel's time zone (#199); the 30-day traffic chart uses the server's local day (#205).
  定时任务和通知：Telegram 备份、线路报告、防滥用通知发送失败会重试，不会重复（#201、#209、#192）；到期提醒按面板时区计算（#199）；30 天流量图按服务器本地日期算（#205）。
- Members and multi-server: member writes recheck permission inside the write (#206, #217, #219); adding or removing a server and syncing wait for a restore in progress (#228); concurrent AI checks share one probe round (#226).
  会员和多服务器：会员的写操作在写入时再检查一次权限（#206、#217、#219）；添加、删除服务器和同步会等正在进行的恢复（#228）；同时发起的 AI 体检共用一轮探测（#226）。
- Subscriptions and the client folder: node names are compared after normalising, and `PASS-RULE` is reserved (#180, #182); client installers in the folder must pass their `.sig` before they count as present, and old versions are cleaned per platform and architecture (#177–#179); the API reports each platform's actual installer version.
  订阅和客户端文件夹：节点名规范化后再比较，`PASS-RULE` 作为保留名（#180、#182）；文件夹里的客户端安装包要通过 `.sig` 校验才算存在，旧版本按平台和架构分别清理（#177–#179）；接口返回每个平台实际的安装包版本。
- Diagnostics: `doctor` reports unknown checks instead of "All good" (#225) and needs the whole rule list (#197); incomplete rule downloads are refused (#196); the monitor reads complete HTTP headers (#193) and bounds its probe workers.
  诊断：`doctor` 遇到未知检查项会报出来，不再显示「全部正常」（#225），规则清单不完整也会报（#197）；规则下载不完整会被拒绝（#196）；监控读取完整的 HTTP 头（#193），探测线程数有上限。
- Deployers (Windows / Mac): saved records are kept per host and SSH port (#227), macOS `._` files and Windows line endings are handled.
  部署器（Windows / Mac）：保存的记录按主机和 SSH 端口区分（#227），能处理 macOS 的 `._` 文件和 Windows 换行。

## 0.2.53

Fixes from the outside review issues and the security review: upgrades, restarts, multi-server sync, accounts and slow requests. The panel looks the same.
按外部审查的 issue 和安全审查修了一批问题：升级、重启、多服务器同步、账号，以及慢速请求。面板外观不变。

- Web: a request's line and headers must arrive within 20 seconds and 32 KB (431 otherwise), and a body within 30 seconds plus its length at 16 KB/s. A client sending one byte every few seconds can no longer hold a worker for ever; a handful of addresses could take all of them before.
  网页：请求行和头部要在 20 秒内、32 KB 以内到齐（否则返回 431），请求体要在 30 秒加上按 16 KB/s 算的时间内到齐。每隔几秒发一个字节的连接不能再一直占着工作线程；以前几个地址就能把它们全部占满。
- Upgrades: a refused `systemctl restart` or `enable` rolls the upgrade back even while the old panel is still running, and the script prints which step failed; a fresh install says so too (#164).
  升级：`systemctl restart` 或 `enable` 失败时，即使旧面板还在运行也会退回上一个版本，并打印是哪一步失败；全新安装失败时也会说明是哪一步（#164）。
- Services: when applying a config stops half way, the cores whose config was already written are still restarted later; this is kept on disk until the machine reboots, so a panel restart in between does not forget it. Switching a protocol off while its core keeps running is an error and is retried (#166, #171).
  服务：写配置写到一半中断时，已经写好配置的核心之后仍会重启；这件事记在磁盘上，直到机器重启，中途重启面板也不会忘。关掉某个协议而它的核心还在运行时，会报错并重试（#166、#171）。
- Multi-server: a sync request checked just before the node key was changed is refused (#170).
  多服务器：节点密钥更换前刚通过验证的同步请求会被拒绝（#170）。
- Accounts: changing an owner's reset day no longer clears the traffic of accounts carved from their quota, and a member invite code uses the inviter's current reset day (#173). The scheduler no longer turns an account an admin just disabled back on, or relabels it as "quota" (#172).
  账号：改重置日时，从这个额度分出去的账号不会被清零；会员邀请码按邀请人当前的重置日注册（#173）。调度器不会把管理员刚停用的账号重新启用，也不会把它改记成「流量用完」（#172）。
- Address and certificate: changing the server address and writing its self-signed certificate take turns under one lock, so two changes at the same time cannot leave an address with another address's certificate (#163).
  地址和证书：改服务器地址和写自签证书排队进行，同时发生两次修改时不会留下地址和证书对不上的情况（#163）。

## 0.2.52

The rest of the outside review issues, the Windows and Mac deployers' install deadline, and wording fixes in the panel. The layout does not change.
外部审查剩下的几个问题、Windows 和 Mac 部署器的安装期限，以及面板的文案修正。布局不变。

- Subscriptions: a server named like a built-in group ("Auto", "节点选择", "DIRECT"…) or like another entry gets its group renamed with a trailing "_", so a two-server profile is no longer rejected by mihomo (#122, from PR #131). Entry names do not change, and a one-server subscription is unchanged.
  订阅：服务器名和内置分组（「Auto」「节点选择」「DIRECT」等）或其他条目同名时，它的分组名后面加「_」，两台服务器的订阅不会再被 mihomo 整份拒收（#122，来自 PR #131）。条目名不变，只有一台服务器时订阅完全不变。
- Monthly reset: a reset missed while the server was off is caught up once when it is back; an account created inside the current period keeps the traffic it used until its first reset day (#124, from PR #131).
  每月重置：服务器关机时错过的重置，开机后补一次；本期内新建的账号，到第一个重置日之前已用的流量不会被清零（#124，来自 PR #131）。
- Settings: when the certificate for a new address cannot be written (for example, the disk is full), the old address and the other changes in that save are put back, and the panel says so, instead of keeping an address without its certificate (#126).
  设置：新地址的证书写不进去时（例如磁盘满了），这次保存的地址和其他改动都会退回原样，并提示保存失败，不再留下没有证书的新地址（#126）。
- Upgrades: a failing `systemctl enable` / `restart` or `journalctl` now goes through the rollback to the previous version instead of ending the script half way; a failed move of the new code no longer leaves only the `.old` copy (#120).
  升级：`systemctl enable` / `restart` 或 `journalctl` 出错时，会照常退回上一个版本，不再让安装脚本停在一半；新代码没能放到位时，不会只剩下 `.old` 那一份（#120）。
- Deployers: the Windows and Mac deployers also stop a remote install after `V2V_INSTALL_DEADLINE` seconds (30 minutes by default) and say it may still be finishing on the server (#157).
  部署器：Windows 和 Mac 部署器也会在 `V2V_INSTALL_DEADLINE` 秒（默认 30 分钟）后停止等待，并提示服务器上可能还在安装（#157）。
- Panel wording (review list P2): confirmation dialogs ask a question and name the action on the button ("删除这 10 个用户？" / "删除"); the restart dialog says connections drop for a few seconds; "使用者" is now "用户" everywhere in the admin panel; colloquial phrases, "其它" and the English captions above page titles in the Chinese panel are gone; English counts use singular and plural; protocol and platform names are written out (Hysteria 2, Windows); the user list shows expiry as "12月6日" and colors dates within 7 days; a few spacing and axis-label fixes.
  面板文案（审查清单 P2）：确认框改成问句标题，按钮写具体动作（「删除这 10 个用户？」/「删除」）；重启代理服务的确认框说明会断线几秒；管理面板里的「使用者」统一改成「用户」；去掉口语、「其它」和中文界面里页面标题上方的英文小标题；英文的数量分单复数；协议和平台写全称（Hysteria 2、Windows）；用户列表的到期日写成「12月6日」，7 天内到期的标成提醒色；修了几处空格和图表横轴的文字。

## 0.2.51

Fixes from an outside code review: reliability, data safety and a few security details. The panel looks the same.
按一次外部代码审查修了一批问题，主要是可靠性、数据安全和几处安全细节。面板外观不变。

- Accounts and data: changing a member's password or credentials refuses a request based on stale data; bulk actions on accounts apply to all of them or none; unread feedback replies are kept across pages and when two replies arrive together; a failed traffic report no longer drops pending access changes.
  账号和数据：基于过期数据的改密码、换凭据请求会被拒绝；批量操作账号要么全部生效，要么都不生效；分页和同时收到两条回复时，未读的反馈回复不会丢；流量上报失败时，待生效的访问规则变更不会丢。
- Backups: a backup is one consistent snapshot of the database; a failed scheduled backup is retried with growing pauses; a restore only replaces the database while the panel is stopped.
  备份：备份导出的是同一时刻的数据库；定时备份失败会隔一段时间重试，间隔逐渐变长；恢复时必须先停掉面板才会替换数据库文件。
- Services: a restart that failed after the new config was written is tried again on the next apply, instead of being treated as done (#141). Speed limits that could not be applied are reported and retried, except on hosts that cannot shape traffic at all. Maintenance deadlines stay right across daylight-saving changes, and probes that miss their deadline count against availability.
  服务：新配置写好但重启失败时，下次应用配置会再次重启，不再当作已经完成（#141）。限速没有生效时会报错并重试；本来就不支持限速的主机除外。维护截止时间在夏令时切换前后保持正确；超时的探测也计入可用率。
- Security: request bodies and answers from joined servers are parsed strictly (duplicate keys, NaN, numbers that are too long and very deep nesting are refused with a clear error); an answer from a joined server over 8 MiB is refused instead of being cut short; first-time setup runs only once even if two requests arrive together; cluster addresses must be public unicast. The docs say plainly that subscription links use HTTP until a certificate is issued, and that the cloud firewall only needs the listed ports open.
  安全：请求内容和子服务器的回复按严格规则解析（重复的键、NaN、过长的数字、嵌套过深都会被拒绝并给出明确错误）；子服务器回复超过 8 MiB 时直接拒绝，不再截断后解析；两个首次设置请求同时到达时只会成功一个；集群地址必须是公网单播地址。文档写明：申请到证书之前订阅链接走 HTTP；云防火墙只需放行列出的端口。
- Deployer: a remote install that stops making progress is cut off after 30 minutes, with a note that it may still be finishing on the server (#157); damaged saved server records are skipped; on Windows it stops if the key file's permissions cannot be made private.
  部署工具：服务器上的安装超过 30 分钟没有结束时断开本机连接，并提示服务器上可能还在安装（#157）；跳过损坏的已保存服务器记录；Windows 上密钥文件无法设为仅自己可读时停止部署。
- Panel: an older refresh no longer overwrites newer data, a saved time zone that is not in the list is kept, the member page ignores answers that arrive after you moved on, and the theme buttons have labels for screen readers. Rule import keeps the rules after an exact domain match.
  面板：旧的刷新结果不会覆盖新数据；不在预设列表里的已保存时区会保留；会员中心切换页面后，忽略之前页面迟到的响应；主题按钮加了读屏标签。导入规则时，精确域名匹配之后的规则不会丢。
- Releases now run the whole test suite before publishing, and CI finds every test file by itself.
  发布前先跑完整测试；CI 会自动找到所有测试文件。

## 0.2.50

Fixes for the most serious problems found in a full review of the admin panel and the member center. The layout and colors are unchanged.
按管理面板和会员中心的全面审阅，修了最严重的几处问题。整体布局和配色不变。

- A joined server whose stored info is missing a field (an older version, a damaged record) is now left out of the subscriptions instead of breaking them: members only lose that server's nodes, and the member page keeps loading. The log gets one warning per server every 10 minutes.
  子服务器保存的信息缺字段时（版本太旧、记录损坏），订阅里跳过这台服务器，不再整份出错：用户只是少了这台的节点，会员中心照常打开。日志里每台服务器每 10 分钟记一条警告。
- Messages from the server appear in the panel's language. The health check gives each item a name, a result and a fix in Chinese, and keeps the original English on hover or tap. A failed sync or certificate check on a joined server says why in Chinese when it can; otherwise it says "sync failed, click to see why". The full message is shown in two lines, and a click shows all of it instead of cutting it at 60 characters. The Telegram /doctor command uses the same Chinese names. A member who signs up with an invite gets the note 邀请码 … in a Chinese panel.
  服务端返回的内容按面板语言显示：体检每一项都有中文名称、结果和修复建议，悬停或点按可以看英文原文；子服务器同步失败、证书检查失败时尽量用中文说明原因，没有译文的写「同步失败，点击查看原因」。错误信息显示两行，点击展开全文，不再在 60 个字处截断。Telegram 的 /doctor 用同样的中文名称。中文面板里，用邀请码注册的用户备注写成「邀请码 …」。
- On a phone, the buttons of a joined server wrap onto a second line instead of running off the screen, and the error sits under the row instead of in a long label.
  手机上子服务器那一行的按钮会自动换行，不再超出屏幕；错误信息放在这一行下面，不再挤在一个很长的标签里。
- Web-address, date-time and phone inputs are styled like the other inputs, so they are readable in dark mode.
  网址、日期时间、电话这几种输入框和其他输入框样式一致，深色模式下也能看清。
- A member who signs in with a password sees the admin's notice right away, without reloading the page.
  用户用密码登录会员中心后，马上就能看到管理员的公告，不用刷新页面。
- If the member page cannot load, it shows the brand, one plain sentence and a "Retry" button, like the admin panel, instead of a bare error.
  会员中心加载失败时，和管理面板一样显示标志、一句说明和「重试」按钮，不再只显示一行英文错误。
- The closed side drawer no longer leaves a shadow along the right edge of the screen.
  侧边抽屉关闭后，屏幕右边缘不再留下一道阴影。

## 0.2.49

Small fixes to the member center and the admin panel after a page-by-page screenshot review. The overall layout and colors are unchanged.
按逐页截图审阅的结果，修了会员中心和管理面板的细节。整体布局和配色不变。

- Device rows look the same everywhere: the name on top (cut short with "…", the full name on hover), then always two lines - platform · version · IP, and "last seen" with the date - with status and buttons on the right. A device without a name is called by its platform, so the platform is not repeated below it. Dates and times never split across lines, and the admin panel now shows the same dates as the member center (the "3 d ago" form is the hover text). Platforms are written Windows, macOS, Android, iOS, Linux.
  设备行在会员中心和管理面板统一成一种排法：最上面是名字（太长时用省略号，悬停显示全名），下面固定两行——「平台 · 版本 · IP」和「最后在线 + 日期」，状态和按钮在右侧。没有名字的设备用平台名作名字，信息行不再重复平台。日期和时间不会被拆到两行；管理面板也改为显示具体日期，「3 天前」改为悬停提示。平台名统一写成 Windows、macOS、Android、iOS、Linux。
- Removing a device is described as it works: the device disconnects the next time it is online and shows that it was removed, and "Restore" lets it connect again. The confirmation asks "Remove this device?" and names the device in quotes. The device-count line only appears when an address is connected, without "(es)".
  「移除」的说明改成和实际行为一致：该设备下次联网时断开并提示已被移除，点击「恢复」后可以重新连接。确认框标题改为「移除这台设备？」，正文写出设备名。「当前有 N 个网络地址在使用这个账号」只在有连接时显示，英文按单复数写。
- The Shadowrocket button fits on one line (the full-config note moves below the buttons), the usage chart never crowds its last date, the Chinese page header says 会员中心 instead of MEMBER, and the duplicate "status" figure is gone.
  小火箭按钮不再折行（「完整配置」的说明移到按钮下方），用量图最后一个日期不再和前一个挤在一起，中文页头的「MEMBER」改为「会员中心」，首屏重复的「状态」一格删掉了。
- The whole admin panel follows the same word list as the member center: written rather than spoken language, "click", "sign in", "member center", "node" instead of "line" in sentences, and "New subscription link".
  管理面板整页按会员中心的用词表统一：书面语、「点击」「更换」、Sign in / member center；句子里的「线路」改为「节点」，「同时在线设备上限」改为「同时在线上限」，「更换订阅链接」「1.0.29 及以上」，「他」改为「该用户」。


## 0.2.48

The member center speaks the same words as the vps2vpn app. Text and date display only; nothing else changes.
会员中心的用词和 vps2vpn 客户端统一了。只改了文字和日期的显示方式，其他都没变。

- A device is now "removed" (移除) rather than "kicked" (踢下线), the same word the app shows on that device. The admin panel's device list says the same.
  设备的「踢下线」改叫「移除」，和那台设备上客户端显示的说法一样。管理面板的设备列表也一起改了。
- Plainer, shorter wording throughout the member center and the error messages it shows: no slang, "node" instead of "line", "sign in" instead of "log in", American spelling.
  会员中心和它显示的错误提示都改得更书面、更简短：不用口语，「线路」改成「节点」，英文 log in 改成 sign in，统一美式拼写。
- Dates read as 11月26日 / Nov 26, with the year only when it is not this year. The expiry and reset days are still the panel's own days.
  日期显示成「11月26日」或 "Nov 26"，不是今年时才带年份。到期日和重置日仍然按面板所在时区的日期。

## 0.2.47

"Sign out all other devices" in the vps2vpn app can be retried safely.
vps2vpn 客户端的「踢掉其他所有设备」可以放心重试了。

- The app's hard kick ends the link it was sent on. If its answer was lost on the way, the app was left with a dead link and no new one, and that device was cut off as well. The app now sends a random `request_id`; for 10 minutes the same request on the old link gets the same new link back (no second new link, not counted again). Everything else on the old link still fails at once.
  客户端的「换链接踢人」会让发请求用的那条链接立刻失效。以前回应要是在路上丢了，客户端手里只剩一条失效的旧链接，又拿不到新链接，这台设备自己也断了。现在客户端带一个随机的 `request_id`：10 分钟内用旧链接加同一个 `request_id` 重发，会拿回同一条新链接（不会再换一次，也不再计次）。旧链接的其他请求照样立刻失效。

## 0.2.46

The vps2vpn app API (0.2.42–0.2.45) checked from the member's side: a paused account, a new link, the limits.
从会员的角度把 vps2vpn 客户端用的接口（0.2.42–0.2.45）检查了一遍：账号暂停、换链接、频率限制。

- A device that reports again within a minute (the app reconnecting) now gets its normal answer instead of "too many requests". Before, a device signed out from the list and reconnecting at once was not told, and stayed connected until its next report half an hour later.
  同一台设备一分钟内再次报到（客户端重连）现在照常回答，不再返回「太频繁」。以前刚被踢下线的设备如果马上重连，就收不到通知，要等半小时后的下一次报到才断开。
- For a paused or expired account the member API lists no servers, the same as its subscription (the app showed servers it could not use).
  账号暂停或到期时，会员接口里的服务器列表是空的，和它的订阅一致（以前客户端会显示用不了的服务器）。
- Checked and now covered by tests: after a new subscription link (from the member page, the app or the admin) every old address answers 404 and every member-centre sign-in ends; a paused account can still send feedback and see its devices; a normal app is never refused.
  核对过、并加了测试：换订阅链接后（会员页、客户端、管理员换都一样）旧地址全部 404，会员中心的登录全部失效；暂停的账号仍能发反馈、看设备；正常使用的客户端不会被限流挡住。

## 0.2.45

The vps2vpn app notices a changed subscription at once (docs/logic-review.md O-10).
vps2vpn 客户端能马上发现订阅变了（docs/logic-review.md O-10）。

- The member API (`api/me`) has `config_version`, a short value that changes whenever this account's subscription would (a server, port, key or name, the routing rules, the account being paused). The vps2vpn app reads `api/me` far more often than it refreshes the subscription, so after "Change port", a new joined server or a server in maintenance it can update at once instead of at the next refresh. Other apps still wait for their refresh interval.
  会员接口（`api/me`）多了 `config_version`：这个账号的订阅只要会变（服务器、端口、密钥、名字、分流规则、账号被暂停），它就变。vps2vpn 客户端读 `api/me` 比更新订阅勤得多，所以面板「换端口」、加了子服务器、标了维护以后，客户端可以马上更新，不用等下一次定时更新。其他软件仍按自己的更新间隔。

## 0.2.44

Phase 2 for the vps2vpn app, third part: devices (docs/phase2-api.md section 2).
第二阶段第三部分：设备管理（docs/phase2-api.md 第 2 节）。

- Once "Let the app register devices" is on (Settings → vps2vpn app updates), the vps2vpn app reports each device (name, platform, version). Members see their devices on the member page and in the app; the admin sees them in the user window. Only the vps2vpn app reports: devices using other apps are not listed, and the page says so.
  打开「让客户端登记设备」后（「设置 → vps2vpn 客户端更新」），vps2vpn 客户端会登记每台设备（名字、平台、版本）。会员在会员页和客户端里能看到自己的设备，管理员在用户窗口里能看到。只有 vps2vpn 客户端会登记，用其他软件的设备不在列表里，页面上写明了。
- "Sign out" one device: the vps2vpn app on it disconnects the next time it is online and shows as removed (it keeps the subscription); "Restore" undoes it. It has no effect on other apps: "New subscription link" still stops every device, and the list then starts again with the device that asked for it.
  把某一台「踢下线」：那台上的 vps2vpn 客户端下次联网时会断开，显示「已被移除」（不删订阅）；点「恢复」可以撤回。对其他软件没有效果：要让所有设备都连不上，仍然用「更换订阅链接」，换完后设备列表只留下发起更换的那一台。
- The device limit is unchanged (it still counts the addresses the server sees); its Telegram notice now names the vps2vpn devices that were online in the last hour.
  设备数上限不变（仍按服务器看到的地址数算）；超限的 Telegram 提醒里会附上最近一小时在线的 vps2vpn 设备名。
- Devices not seen for 90 days are forgotten; devices are not in backups.
  90 天没出现的设备会自动删掉；设备列表不进备份。

## 0.2.43

Phase 2 for the vps2vpn app, second part: one-tap feedback (docs/phase2-api.md section 1). And "Auto" no longer picks a server in maintenance (docs/logic-review.md C-19).
第二阶段第二部分：一键反馈（docs/phase2-api.md 第 1 节）。另外「自动选择」不再挑维护中的服务器（docs/logic-review.md C-19）。

- Feedback: once "Members may send feedback" is on (Members page, or Settings → vps2vpn app updates), the vps2vpn app can send what went wrong with its diagnosis and a redacted log, and the member page has a box for a few words. The Members page lists them; the admin can reply (the member sees it), mark done or delete. Telegram says when one arrives (at most once an hour per account).
  反馈：打开「允许会员发反馈」后（在「会员」页，或「设置 → vps2vpn 客户端更新」），vps2vpn 客户端可以把问题连同诊断结果和打过码的日志一起发来，会员中心网页上也有一个写几句话的框。「会员」页列出所有反馈，管理员可以回复（会员看得到）、标为已处理或删除。收到反馈时 Telegram 会提醒（同一账号一小时最多一条）。
- The server redacts again before storing: the account's own link, UUID and password, and every full IP address (203.0.x.x). Feedback is kept 30 days (20 per account, 500 in all), is not in backups, and goes with the account.
  服务端存之前会再打一次码：这个账号自己的链接、UUID、密码，以及所有完整的 IP 地址（变成 203.0.x.x）。反馈保留 30 天（每个账号 20 条，全部最多 500 条），不进备份，账号删掉时一起删。
- A server marked "maintenance" is left out of "Auto" in every subscription format (Clash, sing-box, Shadowrocket), so apps other than ours stop switching to it; it can still be picked by hand, and its name does not change. It comes back by itself when the maintenance ends. Other apps notice after their next subscription update, so mark it ahead of time.
  标成「维护中」的服务器不再进「自动选择」（Clash、sing-box、小火箭都一样），用其他软件的人也不会被自动切过去；手动仍能选，名字不变。维护结束后自动回来。其他软件要等下次更新订阅才生效，所以请提前标。

## 0.2.42

Phase 2 for the vps2vpn app, first part: server status (docs/phase2-api.md section 3).
第二阶段（给 vps2vpn 客户端的接口）第一部分：服务器状态（docs/phase2-api.md 第 3 节）。

- On the Servers page, each server (this one and every joined one) can be marked "maintenance" or "congested", with a note and an optional time when it goes back to normal by itself. Off until "Tell the app which servers are in maintenance or congested" is turned on (Servers page, or Settings → vps2vpn app updates).
  「服务器」页可以把每台服务器（本机和每台子服务器）标成「维护中」或「拥堵」，附一句说明，还可以填一个自动恢复正常的时间。要先打开「向客户端公布服务器状态」（在「服务器」页，或「设置 → vps2vpn 客户端更新」），默认关。
- The member API (`api/me`) then has `features.node_status: true` and a `nodes` list: each server the account gets, its group and entry names exactly as in the subscription, and its status. The vps2vpn app greys out a server in maintenance and skips it when choosing automatically.
  打开后，会员接口（`api/me`）里 `features.node_status` 为 true，并多一个 `nodes` 列表：这个账号能用的每台服务器、它在订阅里的分组名和节点名（一字不差）、它的状态。vps2vpn 客户端会把维护中的服务器标灰，自动选线路时跳过。
- Other apps: subscriptions do not change. A server in maintenance is named in the subscription's announcement (Hiddify, Happ and others show it) and at the top of the member page.
  其他软件：订阅内容不变。维护中的服务器会写进订阅公告（Hiddify、Happ 等会显示），会员页顶部也会显示。

## 0.2.41

Business-logic review, third part (docs/logic-review.md, L-13..L-15), and moving the main server.
业务逻辑审查第三部分（docs/logic-review.md，L-13..L-15），以及主服务器换机器。

- Expiry dates follow the time zone in Settings: an account "usable through 31 December" stops at 23:59:59 that day there, not in the time zone of the admin's browser. The users list, the member page, Telegram and the CSV show the date in that time zone too.
  到期日按设置里的时区算：「用到 12 月 31 日」就是那个时区当天 23:59:59 到期，不再按管理员浏览器所在的时区。用户列表、会员页、Telegram、CSV 显示的日期也按这个时区。
- Changing an account's reset day no longer wipes its traffic at once or stretches the period to about 50 days: the current period runs until the new day next comes, and the panel says which day that is after saving.
  改账号的重置日时，不再马上清零，也不会让这一期拖到 50 天左右：这一期用到新的重置日那天为止，保存后面板会告诉你是哪一天。
- Quieter Telegram: a core that crashes and comes back is reported every 6 hours instead of every hour (one that does not come back: still hourly); an account over its device limit once a day (every 6 hours when it is paused for it); a failing certificate renewal once a day; several joined servers unreachable in the same minute make one message.
  Telegram 少打扰：核心挂了又自己恢复的，6 小时说一次（以前每小时，整夜刷屏；重启失败的仍每小时说）；账号超过设备上限，一天说一次（开了「超了暂停」的 6 小时一次）；证书续期失败一天一次；同一分钟里几台子服务器都连不上，合成一条。
- Installing with `V2V_PANEL_PORT=<port>` puts the panel (and so every subscription link) on that port, and stops if it is taken. This is how a new main server keeps everyone's links: see docs/move-main-server.md.
  安装时加 `V2V_PANEL_PORT=<端口>`，面板（也就是所有订阅链接）就用这个端口，端口被占用就停下。新主服务器要让大家的链接不用换，就靠这个，见 docs/move-main-server.md。
- tools/legend_import.py reports the old panel's nodes, per-node billing rates, relays, and any setting or account field it does not import.
  tools/legend_import.py 的报告会列出旧系统的节点、按节点的计费倍率、中转，以及没有导入的设置项和账号字段。

## 0.2.40

Business-logic review, second part (docs/logic-review.md, L-09..L-12).
业务逻辑审查第二部分（docs/logic-review.md，L-09..L-12）。

- Removing a joined server that cannot be reached right now no longer forgets it. It leaves every subscription at once, and the panel keeps telling it (every 5 minutes, for up to 30 days) until it answers: then the accounts it got from here are deleted there and their last traffic is billed. The panel shows it as waiting, with a "Stop waiting" button; after 30 days a Telegram notice says what to do on that server.
  移除一台暂时连不上的子服务器时，不再马上忘掉它。订阅里马上没有它，面板会继续通知它（每 5 分钟一次，最多 30 天），它一上线就删掉从这里同步过去的账号，并记上最后用的流量。面板上显示「等它上线」，有「不等了，直接删」按钮；30 天后发一次 Telegram 提示，告诉你在那台上怎么做。
- "Auto" no longer switches to a server whose traffic counts more than once (×2, ×5): members burned quota several times as fast without choosing it. Such a server stays in the list with its rate in its name; when every server costs more, "Auto" uses them all. Clash, sing-box and Shadowrocket subscriptions.
  「自动选择」不再切到流量按多倍计的服务器（×2、×5）：以前会员没选过它，却会用掉几倍的流量。这样的服务器仍在列表里，名字带倍率；所有服务器都超过 1 倍时，「自动选择」照常全用。Clash、sing-box、小火箭三种订阅都改了。
- The IP-change notice no longer says apps pick up the new address by themselves: without a domain, the subscription links name the old IP, so everyone needs their new link. A joined server's notice says the main server handles it. Changing the server address in Settings says the same.
  服务器 IP 变了以后的通知不再说「软件会自己更新」：没有域名时订阅链接里写的是旧 IP，要把新链接重新发给每个人。子服务器的通知会说「主服务器会自己处理」。在设置里手动改服务器地址时也有同样的提示。
- Pasted values: a join code with line breaks or invisible characters (zero-width space, BOM) is accepted; an obfuscation password with spaces, line breaks, commas or invisible characters is refused with the reason (it used to be saved, and Hysteria 2 then failed while Reality still worked).
  粘贴的值：加入码里带换行或看不见的字符（零宽空格、BOM）也能用；混淆密码带空格、换行、逗号或看不见的字符时会被拒绝并说明原因（以前会原样保存，结果 Hysteria 2 连不上，Reality 却照常能用）。

## 0.2.39

Tenth outside review (round 11, server part S11-01..03).
第十次外部审计（第 11 轮，服务端 S11-01..03）。

- Invite codes: traffic covered by a top-up approved for this period no longer counts against what a member may share, so using a top-up no longer voids the member's own unused invite codes. The top-up itself still cannot be shared (it ends at the next reset).
  邀请码：本期批准的加流量先用来抵已用流量，不再算进「还能分享多少」里，所以用了加的流量不会再让会员自己没用掉的邀请码作废。加的流量本身仍然不能分享出去（它在下次重置时就没了）。
- Notices: an account that goes past its whole quota in one step and slows down is told "used up, slowed down" only, without an "80% used" notice right after it.
  通知：一次就用超整个额度、被降速的账号，只收到「流量已用完，已降速」，后面不再跟一条「已用掉 80%」。
- HTTPS certificate check: the cached answer now notices a certificate replaced with the same time stamp, or a path that points to another file (it used to keep the old answer for up to a minute).
  HTTPS 证书检查：证书被换成时间戳相同的新文件、或路径改指向别的文件时，缓存的结果会马上更新（以前最多会沿用旧结果一分钟）。
- S11-01 (slowed-down accounts on joined servers) was already fixed in 0.2.37.
  S11-01（子服务器上的降速账号）在 0.2.37 已经修好。

Business-logic review (docs/logic-review.md): the code did what it said, but not what a person would expect.
业务逻辑审查（docs/logic-review.md）：代码按写的在跑，但不符合正常人的预期。

- Removing a joined server now tells it first: the accounts it got from the main server are deleted there, their last traffic is billed, and it is no longer marked as managed. They used to keep working there for good, unbilled. If it cannot be reached, the panel says so and how to clear it (press "New join code" on that server).
  移除子服务器时会先通知它：删掉从主服务器同步过去的账号、记上最后一段流量、解除「被管理」状态。以前这些账号在那台上会一直能用，流量也不再计费。连不上时面板会直接说，并告诉你去那台点「换一个加入码」。
- Panel hints that are only true for the vps2vpn app say so: the traffic ranking switch, the line-trouble alert (other apps never report, so no alert does not mean all is well) and the client-update folder (other apps get nothing from it).
  只对 vps2vpn 客户端成立的提示都写明了：流量排行开关；线路告警（其他软件不会报告，所以没告警不代表都正常）；客户端更新（其他软件收不到）。
- The change-port hint no longer promises "within 12 hours": it follows the subscription refresh setting, and Shadowrocket without auto-update needs a manual update.
  换端口的提示不再说「12 小时内」：实际按「订阅自动更新间隔」，没开自动更新的小火箭要手动更新。
- The device limit says it counts IP addresses (several devices on one Wi-Fi count as one).
  设备上限写明是按 IP 数算的（同一个 Wi-Fi 下的几台算一台）。
- Member page: an account without a monthly reset is no longer told its top-up ends "at the next reset".
  会员页：不按月重置的账号，不再说加的流量「到下次重置日取消」。
- A domain certificate whose renewal keeps failing is reported a week before it runs out (it used to be 36 hours, often too late to fix port 80 or DNS).
  域名证书续期一直失败时，提前一周通知（以前要等到只剩 36 小时，常常来不及修 80 端口或域名解析）。

## 0.2.38

Speed limits come back after their ifb device was deleted.
限速网卡被删掉以后，限速能自己恢复。

- Found while checking 0.2.37 on the test server: once the download-limit device (`v2vifb0`) was deleted, the redirect rule left on the network card no longer named it, so it was not recognised as ours and every attempt to set the limits up again failed ("Exclusivity flag on"). The rule is now recognised by our own mark, removed, and the limits are rebuilt.
  在测试服务器上检查 0.2.37 时发现：下载限速网卡（`v2vifb0`）被删掉以后，网卡上剩下的转发规则里就看不到它的名字了，面板认不出这条规则是自己的，于是每次重新设置限速都会失败（"Exclusivity flag on"）。现在按我们自己的标记认出这条规则，先删掉再重建限速。

## 0.2.37

Ninth outside review (round 10, server part S10-01..05).
第九次外部审计（第 10 轮，服务端 S10-01..05）。

- Speed limits: checking whether the kernel can hold limits now uses a test device of its own, so `vps2vpn doctor` can no longer delete the live download-limit device while the panel sets it up. The limits count as working only when every piece is there (upload and download classes, the ifb device up, the redirect to it, the nft rule). After a firewall reload that wiped the nft table, the panel sets them up again within 5 minutes and `vps2vpn doctor` reports it until then.
  限速：检测内核能不能限速时，改用一个单独的测试网卡，`vps2vpn doctor` 不会再在面板设置限速的同时把正在用的下载限速网卡删掉。只有每一部分都在（上传和下载的限速规则、ifb 网卡已启用、转发到它的规则、nft 规则），才算限速在起作用。防火墙重载清掉 nft 表以后，面板 5 分钟内会重新设好；在那之前 `vps2vpn doctor` 会报出来。
- Joined servers: the main server now tells each joined server which accounts are slowed down because their quota is used up. A joined server that can no longer hold one to its speed (Reality and TUIC turned off there, or limits stopped working) leaves it out right away instead of running it at full speed until the next sync.
  多服务器：主服务器会告诉每台子服务器哪些账号是「流量用完正在降速」。子服务器如果已经没法限速（那台上关了 Reality 和 TUIC，或者限速失效），会马上不再提供这个账号，而不是在下次同步前让它全速使用。
- Migration tool (`--lines`): the Reality short id may be upper case and must be whole bytes; the Hysteria 2 obfuscation must be salamander with a password of 1–64 characters without spaces; a key that is no X25519 key, or ports that collide with the new panel (panel on 443, Hysteria 2 and TUIC on the same port, a port inside the hop range) are refused with a plain message; the output goes through a temporary file of its own.
  迁移工具（`--lines`）：Reality short_id 可以是大写，但必须是整字节；Hysteria 2 混淆必须是 salamander，密码 1–64 个字符、不能有空格；私钥无效，或者端口和新面板冲突（面板占了 443、Hysteria 2 和 TUIC 同一个端口、端口落在跳端口范围里）都会用大白话拒绝；结果文件先写到它自己的临时文件再改名。
- One-click deployers (browser, Windows, Mac): `ssh -p 2222abc …` no longer takes a port that is not a number, and `ssh -l ROOT …` becomes `root`, the same as `-p2222abc` and `ROOT@host` already did.
  一键部署（网页、Windows、Mac）：`ssh -p 2222abc …` 不再把不是数字的端口带进来；`ssh -l ROOT …` 会变成 `root`，和 `-p2222abc`、`ROOT@host` 的处理一致。
- Panel and member page: an emptied number box is no longer sent as 0. Approving a top-up with the box left empty approves what was asked (the dialog now says so); an empty quota in the invite form no longer creates unlimited invite codes by accident.
  面板和会员页：清空的数字框不再当成 0 发出去。批准加流量时把框留空，就按申请的数量批准（弹窗里也写了）；邀请码表单里流量留空，不会再意外生成不限流量的邀请码。

## 0.2.36

A switch for the app's traffic ranking.
客户端「流量排行」开关。

- Settings → vps2vpn app updates has a new switch, "Show the traffic ranking in the app", off by default. When it is on, the member API (`<subscription link>/api/me`) also returns `"features": {"traffic_rank": true}`, and our app shows live traffic per app. Apps that do not know the field ignore it, and an app that does not find it keeps the ranking hidden.
  设置 → vps2vpn 客户端更新 里新加一个开关「在客户端里显示流量排行」，默认关。打开后，会员接口（`<订阅链接>/api/me`）多返回 `"features": {"traffic_rank": true}`，我们的客户端就会显示每个应用实时用了多少流量。不认识这个字段的老客户端会忽略它；读不到这个字段的客户端不显示排行。

## 0.2.35

Member page walkthrough (invites and top-up requests).
成员页走查（邀请和申请加流量）。

- When the admin approves less (or more) than a member asked for, both the member page and the admin's request history show what was asked, e.g. "+5 GB (asked for 10 GB)", so the member can see why the amount differs.
  管理员批准的流量和成员申请的不一样时，成员页和管理员的申请记录都会显示原来申请了多少，例如「+5 GB（申请了 10 GB）」，成员能看出为什么数量不同。
- Chinese error messages no longer put a space between the field name and the message ("端口必须在…").
  中文错误提示里，字段名和后面的话之间不再多一个空格（「端口必须在…」）。
- English on a phone: a long app name in the member page's import box no longer makes the page wider than the screen.
  英文界面在手机上：成员页「导入」框里长的 App 名字不会再把页面撑得比屏幕宽。

## 0.2.34

- Windows and browser deployers: a pasted `ssh "ubuntu@203.0.113.10"` (or `-l "ubuntu"`, `'root'@203.0.113.10`) no longer leaves a quote in the user name or splits the address in two. All three deployers now read a pasted target the same way.
  Windows 部署器和网页版部署器：粘贴 `ssh "ubuntu@203.0.113.10"`（或 `-l "ubuntu"`、`'root'@203.0.113.10`）时，用户名里不会再多出一个引号，地址也不会被拆成两段。三个部署器现在用同样的方式读粘贴进来的地址。

## 0.2.33

Fixes from the eighth outside review.
第八轮外部审计的修复。

- With a trusted certificate, the old panel's subscription links (`/sub/<token>.html`, `.conf`, `.yaml`, `/import/...`) now move to HTTPS first, as `/s/<token>` already did. Before, the `.html` link redirected over plain HTTP and sent the token in the clear a second time.
  有可信证书时，旧面板的订阅链接（`/sub/<token>.html`、`.conf`、`.yaml`、`/import/...`）也会先跳到 HTTPS，和 `/s/<token>` 一样。以前 `.html` 链接会在明文 HTTP 上再跳一次，token 又明文发了一遍。
- Clash and sing-box DNS rules follow the routing order exactly. A domain in your own proxy list (or a sub-domain of a built-in direct one) is looked up by the remote resolver, not a Chinese one, so its traffic and its DNS go the same way.
  Clash 和 sing-box 的 DNS 规则与分流规则的顺序完全一致。你自己代理列表里的域名（或者内置直连域名的子域名）会交给国外 DNS 解析，不再问国内 DNS，流量和 DNS 走同一条路。
- Client auto-update: a release that has only a Windows installer (or whose Android build failed to download this time) no longer deletes the older Android APK. Versions such as 1.0 and 1.0.0 count as the same, so nothing is downloaded twice.
  客户端自动同步：新版本只有 Windows 安装包（或者这次安卓包下载失败）时，不会再删掉旧的安卓 APK。1.0 和 1.0.0 算同一个版本，不会重复下载。
- The monthly reset time zone is not stuck on the server's clock for 30 seconds after the database was briefly busy, and a reading taken while you changed the setting no longer brings back the old zone.
  数据库短暂繁忙时，月重置时区不会在 30 秒内一直按服务器本地时间算；改时区设置的同时有读取在进行，也不会把旧时区写回去。
- `vps2vpn doctor` counts only the accounts this server serves when it checks speed limits; accounts that only use other servers no longer cause a false warning.
  `vps2vpn doctor` 检查限速时只统计这台服务器实际服务的账号；只用其他服务器的账号不会再引起误报。
- The server's monthly traffic reset day can be 1-31; in shorter months it falls on the last day.
  服务器流量重置日可以设 1–31 号；小月没有那一天时按月底算。
- Whole-number fields (ports, days) refuse 443.9 instead of quietly cutting it to 443.
  端口、天数这类整数字段收到 443.9 时会报错，不再悄悄截成 443。
- Mac deployer: a pasted IP, user or port in quotes is kept as it is (it used to become the letter x); `SSH` and `ssh.exe` are recognised, and `-p2222abc` is not taken as a port.
  Mac 部署脚本：粘贴时带引号的 IP、用户名、端口会原样保留（以前会变成字母 x）；能识别 `SSH` 和 `ssh.exe`，`-p2222abc` 不再被当成端口。
- Migration tool (`tools/legend_import.py`): refuses bad UUIDs, passwords that cannot go into a subscription, and non-numeric counts before writing anything; uses the new panel's time zone for this month's reset; writes the result readable by its owner only.
  迁移工具（`tools/legend_import.py`）：写入任何东西之前，先拒绝格式不对的 UUID、写不进订阅的密码和不是数字的计数；本月重置按新面板的时区算；结果文件只有所有者能读。

## 0.2.32

- Clearing the traffic-rate box on the servers page and saving no longer sets it to 0 (which meant "this server's traffic is not counted"). An empty number box now says what it needs; an empty server reset day means the 1st.
  多服务器页把流量倍率框清空后保存，不会再存成 0（0 表示这台服务器不计流量）。空的数字框现在会提示该填什么；服务器重置日留空按 1 号。
- On Windows, a user's details and the "Done!" page have an "Open in the vps2vpn app" button, and the app hint recommends the vps2vpn app there, as the member page does.
  在 Windows 上，使用者详情和「搞定」页加了「在 vps2vpn 客户端中打开」按钮，App 推荐也改成首推 vps2vpn 客户端，和成员页一致。
- Phones: long installer paths on the settings page and long English button labels wrap instead of widening the page.
  手机上：设置页的安装包路径、英文界面里较长的按钮文字会换行，不再把页面撑宽。

## 0.2.31

- Clash subscriptions no longer carry `global-client-fingerprint`. Current mihomo removed it and logs an error for it on every start; the Reality line still sets its own fingerprint.
  Clash 订阅去掉了 `global-client-fingerprint`。新版 mihomo 已删除这个设置，每次启动都会报错；Reality 线路仍然在自己的配置里带指纹。
- `vps2vpn doctor` checks on the network card that speed limits are really set up, and names the card. Before, run on its own it always said OK and showed "limited on ?".
  `vps2vpn doctor` 会到网卡上确认限速真的设好了，并显示网卡名。以前单独运行时总是显示正常，网卡名显示成「?」。

## 0.2.30

- **Uninstall works again.** In 0.2.29 it stopped half way on a server where no speed limits were set: the services stopped, but the files stayed. Each speed-limit cleanup step may now fail without ending it. If you ran the 0.2.29 uninstall, run uninstall again.
  **卸载恢复正常。** 0.2.29 在没设过限速的服务器上卸载会中途停下：服务停了，但文件还在。现在限速清理的每一步失败都不会打断卸载。用 0.2.29 卸载过的，请再执行一次卸载。

## 0.2.29

- **Slowed-down accounts stay slow on every server.** An account whose quota is used up and that slows down instead of stopping now runs only on servers that can hold it to that speed (speed limits work there and it has Reality or TUIC). Other servers switch it off until the next reset or more quota, and leave it out of the subscription. Before, a joined server without speed limits (a container, or Hysteria 2 only) let it run at full speed. An account with no such server stops, as before.
  **降速的账号在每台服务器上都是慢的。** 流量用完后降速（不停用）的账号，只在能限速的服务器上运行（那台能限速，且开了 Reality 或 TUIC）。其他服务器在重置或加量前把它关掉，订阅里也不再列出这些服务器。以前，不能限速的子服务器（容器，或只开了 Hysteria 2）会让它全速跑。一台能限速的服务器都没有的账号照旧停用。
- "Sync now" on a paused server keeps every account off there, as the regular sync does.
  对已暂停的子服务器点「立即同步」，上面的账号仍保持关闭，和定时同步一致。
- An account removed from a joined server has its last traffic there billed. Before, up to a minute of it was lost.
  账号从子服务器移除时，最后一段流量也会记账（以前最多丢一分钟）。
- A device pause that ends on a used-up account that slows down now starts it again, slowed down. Before, it stayed stopped.
  设备超限暂停结束时，如果流量已用完且设了降速，账号会直接以降速状态恢复（以前会一直停着）。
- DNS: names the proxy carries (Google's `.cn` names and your own proxy list) are looked up by the remote resolver, not the Chinese one. Your direct list still wins.
  DNS：走代理的域名（Google 的 `.cn` 域名和你自己的代理名单）改用海外 DNS 解析，不再问国内 DNS；直连名单仍然优先。
- "Cannot connect" alerts are per server: one server's broken Hysteria 2 no longer silences alerts about another for six hours.
  「连不上」告警按服务器分开：一台服务器的 Hysteria 2 出问题，不会再把其他服务器的同类告警静音 6 小时。
- Uninstalling now also takes down the speed limits (the kernel queues, the helper interface and their firewall table). Before, traffic stayed shaped until a reboot.
  卸载时一并清掉限速（内核队列、虚拟网卡和防火墙表），以前要重启才消失。
- The panel refuses `true` / `false` where a number is expected. Before, `true` quietly became 1: a port of 1, or a quota of 1 GB.
  面板里要填数字的地方不再接受 true / false（以前会被当成 1，比如端口变成 1、流量变成 1 GB）。
- Member page: a plan that shared all its quota shows 0 B, not unlimited. The member QR code gets the same protections as the panel's.
  成员页：额度全部分出去的账号显示 0 B，不再显示不限；成员页二维码和面板的一样加了防护。
- On a server without speed limits, the panel now says correctly what happens to accounts that slow down.
  在不能限速的服务器上，面板对「用完后降速」的说明改正了。
- Smaller fixes:
  - A line break in an account name can no longer break the Clash file's first line.
  - The network rates in the status view no longer freeze when the clock is set back.
  - In a container, the slow-down's helper interface no longer doubles the download counter.
  - Two apps fetching one subscription in turn no longer write to the database on every fetch.
  - Restoring a backup signs out panel sessions as well.
  - Renaming an account drops control characters, as creating one does.
  - A new node key is set under the sync lock.
  小修复：账号名里的换行不会再破坏 Clash 配置第一行；系统时钟回拨时网速显示不再卡住；容器里降速用的虚拟网卡不再让下行统计翻倍；两个 App 交替拉同一个订阅不再每次都写数据库；恢复备份时面板登录也一并退出。

## 0.2.28

- **Moving from an older panel.** `tools/legend_import.py` merges an old panel's accounts (and its routing rules) into a vps2vpn backup that you restore in Settings. Each account keeps its subscription link, credentials, quota, this period's usage and top-up, expiry, invites and member password; whatever cannot be carried over exactly is listed.
  **从旧面板搬过来。** `tools/legend_import.py` 把旧面板的账号（和分流规则）合并进 vps2vpn 备份，在「设置 → 恢复备份」里导入。订阅链接、密码、流量、本期用量和加量、到期时间、邀请关系都保留；带不过来的会逐条列出。
- **Old subscription links keep working:** `/sub/<token>.yaml`, `.ipv4.yaml` (IPv4 entries only), `.conf` (Shadowrocket) and `/import/<token>.html`, `/sub/<token>.html` (the account's page). A switched-off account gets 403 for `.conf` and `.html`, as before.
  **旧订阅链接照样能用**（Clash、只要 IPv4 的 Clash、小火箭、导入页）；停用的账号访问 `.conf` 和 `.html` 返回 403。
- **Reset on the 29th, 30th or 31st:** in a shorter month the reset falls on its last day.
  **重置日可以设 29–31 号**：小月就在月底那天重置。
- **Time zone for monthly resets** (Settings → basics): UTC+8 and other offsets, or a zone name. Empty keeps the server's own clock, as before.
  **每月重置的时区**（设置 → 基本）：默认仍按服务器自己的时间。
- Custom direct / proxy / block lists take up to 10,000 domains each (was 500).
  自定义直连 / 代理 / 拦截名单每个最多 1 万条（原来 500）。
- Deployers: the IP box takes `user@host:port` or a whole pasted `ssh` command; clearer hints for a closed connection or a mistyped address.
  部署器：IP 框可以填 `用户名@IP:端口`，或者直接粘贴整条 ssh 命令；连接被断开、地址写错时提示更清楚。

## 0.2.27

- **Line order: TCP first.** A new switch under routing in the panel puts Reality (TCP) ahead of Hysteria 2 and TUIC (UDP) on every server in the subscription, for networks that slow UDP down. IPv4 entries stay ahead of their IPv6 copies. Off by default; nothing changes until you turn it on.
  **线路优先顺序：TCP 优先。** 面板「分流」里新增开关：订阅里每台服务器先用 Reality（TCP），再用 Hysteria 2 / TUIC（UDP），适合 UDP 常被限速的网络。默认关闭。
- An approved top-up now lifts a slow-down at once, when the new quota covers what was used.
  批准加流量后，如果新额度够用，降速立刻解除。
- Speed-limit cleanup also removes an ingress qdisc that a failed setup left with only its connmark step, but only next to our own root qdisc.
  限速清理时，失败残留的入站规则也会清掉（只清我们自己的）。
- Quota checks settle invite trees up to 32 levels deep in one run; billing on a server with a traffic rate never goes below zero.
  多层邀请的流量结算一次最多处理 32 层；倍率计费不会出现负数。

## 0.2.26

Fixes from a sixth outside review of the speed-limit and slow-down features.

**Speed limits and slowing down**
- On a server with only Hysteria 2 on, a limited account is no longer locked out: Hysteria cannot hold one account to a speed, so there it keeps Hysteria at full speed (as its subscription already assumed), and "slow down instead of stopping" stops the account as on a server without limits.
- An account switched off by hand or paused for its devices is not "slowed down" (and not reported as such) when its quota runs out; it stays off.
- After a top-up that is used up again in the same period, the owner is told about the slow-down again, and a manual traffic reset re-arms that message too.
- The kernel's speed classes get a fixed quantum, so 1-5 Mbps slow-downs no longer make the kernel warn and burst; an empty ingress queue left by a failed attempt is cleaned up instead of blocking every later one. Odd values (not a finite number) are ignored.

**Accounts and invites**
- Someone who registers with a member's invite code gets the servers and speed limits the member has now, not the ones when the code was made, so tightening a member also covers codes already handed out.
- Invite trees more than two levels deep settle in one quota check.

**Subscriptions and pages**
- A joined server whose name clashes with another keeps its "x2" rate in the group name.
- The member page counts only the servers this member may use and that are not paused.
- "No vps2vpn app yet?" on the member page downloads the installer from this panel when it holds one (GitHub is often out of reach before the app is installed).
- The plain subscription page shows 0 B, not 1 B, for an account that shared all its quota, and names the app in English on an English panel.

**Tests**
- The installer's snapshot test matches its bilingual rollback hint (CI had failed since 0.2.23).

## 0.2.25

- Google Play downloads no longer stall in China. Its `services.googleapis.cn` (and `google.cn`) matched the China list's catch-all ".cn goes direct" rule, but these names lead to Google servers that are blocked there; they now go through the proxy in every app format. An owner's own direct list still wins.

## 0.2.24

- The member page and the plain subscription page have an "Open in the vps2vpn app" button: one tap opens the vps2vpn client and imports the subscription, with a download link under it. On Windows it is the main button, and the app lists now recommend the vps2vpn client (macOS still recommends Clash Verge Rev).
- The one-click deploy page uses the same look as the owner panel. On Windows, when no VPN app is found, it offers the vps2vpn client. The "clear chosen key" button only shows once a key is chosen, and the tab title is in Chinese.

## 0.2.23

- The owner panel keeps the open page in the address (for example `#users`). Reloading, or reopening the panel on a phone, stays on that page instead of jumping back to the overview, and the browser's or phone's Back button returns to the previous page instead of leaving the panel.
- On a phone, Back closes an open account panel first, instead of switching pages under it.
- The one-click deployer writes its install log in Chinese (the server's install steps in English and Chinese). The deploy page opens this log by itself when something fails, so you can see which step stopped without reading English.

## 0.2.22

- An account set to expire "N days from first use" now starts its clock on a x0 (free) server too. There its traffic is billed as 0 bytes, so before, the clock never started and the account never expired.

## 0.2.21

The member page, walked through as a member would use it, plus two clearer labels in the owner panel.

**Member page**
- Opened inside WeChat or QQ, the page says to use "Open in browser" (those apps cannot hand a link to a VPN app).
- "Invite friends" says plainly that a friend's share leaves your monthly quota as soon as they register, and how to take it back.
- GB promised to unused invite codes is shown, and "left" counts it. A code the inviter can no longer honour is marked void instead of "usable".
- Changing the subscription link shows the new link at once, with a copy button. Opened from the personal link, the warning says this page's address stops working too.
- A taken name or a short password at sign-up keeps the typed passwords and no longer counts toward the wrong-code limit.
- Stash and Karing get their own import buttons, and the app list says which iPhone apps cost money.
- The subscription landing page shows the same quota as the member page (with top-ups, minus shares).
- Opened from the personal link, a new password can be set without the old one.

**Owner panel**
- The users list says "resets on day N each month" and "at most N devices" instead of bare symbols; the server pause and sync buttons explain themselves on hover.

## 0.2.20

The rest of the owner-panel walkthrough.

**Joined servers**
- On a joined server, the main server's accounts are shown read-only, with a note to change them on the main server. They used to look editable, but every change was ignored or undone at the next sync (a deleted account came back). Single and bulk actions on them are refused while the server is joined. Once it has left, the leftovers can be deleted.

**Settings**
- With a domain set, typing a different server address is refused with a reason, instead of being silently replaced by the domain. Clearing the domain asks for this server's IP, instead of leaving subscriptions on the old domain and automatic IP repair off.

**Overview**
- The 30-day traffic figure adds up the same 30 days as the chart (it counted 31), and is labelled as user traffic as billed. A ×2 server counts double there, unlike "this server, this month".

**One-click deploy and installer**
- `deploy-mac.command` and `install.sh` are executable in the repository, so double-clicking the macOS deployer from the GitHub zip no longer says "no access privileges".
- Double-clicking `deploy-windows.bat` inside the zip (without extracting) says to extract the zip first, instead of asking to install Python.
- `install.sh` explains its three common errors (not root, download failed, panel failed to start) in Chinese too, with what to do next.
- README: extract first, the simplest firewall rule, and how phones import from the Windows window.

## 0.2.19

A walk through the owner's panel, as an owner running it for family and friends would use it.

**Moving, pausing and removing servers**
- Restoring a backup on a new server keeps this panel's secret path and port, and this server's address unless the backup has a domain. Before, the page went to "404" right after "restored", and subscriptions pointed at the old server's IP.
- A restore keeps this period's approved top-ups (0.2.18 left them out).
- Removing a joined server takes it out of every account and invite code that named it. Someone limited to that server alone keeps this server, instead of an empty subscription.
- A paused joined server is still synced, with every account switched off there. Before, people paused or removed meanwhile kept using it, and its traffic went uncounted until it was resumed.

**Accounts**
- Quotas and speeds with decimals (2.5 GB from a member's invite, 0.5 GB added in bulk) can be saved in Edit. The form used to refuse them with a browser bubble.
- "Slow down instead of stopping" applies only where speed limits hold. On a server without them (a container VPS), an account that used up its quota stops as before, instead of running unlimited.
- An account that shared its whole quota with invitees shows as used up, not "unlimited".
- Switching on an account that is expired or out of quota says why it stays paused, instead of "saved" (one account or in bulk).
- The account details label the total after shares and top-ups "实际可用额度", with the plan beside it.

**Wording**
- Bulk "加流量" is now "永久提高上限", which is what it does. Approving a request is the top-up for this period. The approve dialog names the field to change for good (「流量上限」) and says that an account without a reset day keeps a top-up until its traffic is reset by hand. Resetting traffic warns that the top-up ends too.
- The Telegram pairing command no longer changes when the page refreshes after it was sent to the bot.

## 0.2.18

A walk through the member page and the owner's request queue, as a member and as the owner would use them.

**Traffic requests**
- Approving a member's request for more traffic is now a top-up for the current period. It ends at the account's next traffic reset (the monthly one, or a reset by hand). Before, it raised the monthly plan for good, which neither side expected. The approve dialog says so; to raise a plan for good, change the quota under Edit. The member page and the account's details both show "+X GB this period", and backups carry it. A slowed-down account speeds up again as soon as the top-up covers what it used.

**Member page**
- A paused account's usage bar in the app now shows the same total as the member page. It used to show the plan without taking off the share given to invitees.
- Members can only make invite codes while the member centre (the sign-up page) is on. The password section is hidden when there is no login page to use it on.
- "Create code" copies the ready sign-up link instead of the bare code, and the suggested amount never exceeds what can still be shared.
- The "quota used up" notice only suggests asking for more when requests are on. It gives the reset date, or says to ask the admin when the account never resets.
- "Too many devices" names the limit and says to close the extra devices. An account that expires N days after first use says so instead of "never". Unlimited accounts no longer see a request form they cannot use.

**One-click deploy and installer**
- The deployers refuse a PuTTY `.ppk`, a public key or a passphrase-protected key up front and say what to use instead.
- A server that wants another login user (AWS: "Please login as the user ubuntu") is retried once as that user; the macOS deployer without Python names the user to try. Only AWS-named `.pem` keys default to `ubuntu` now, not every `.pem`.
- The macOS deployer accepts a key with Windows line endings; the web deployer checks that Windows' own OpenSSH is new enough before a password login.
- While the cloud firewall still blocks the lines, the finish screens (web, Windows, macOS) say "one more step" instead of "done", and list what to do next: add people, add a server, upgrade. The macOS one no longer says no VPN app was found when one was.
- `install.sh` run through `curl | bash` no longer picks up a `vps2vpn` folder in the current directory instead of the verified release.

## 0.2.17

**Airport features**
- **Speed limit per account** (Mbps). Set it on the account, on an invite code (accounts made from it get it), or leave it at 0 for none. It holds on every server the account uses: the main server sends each joined server the speed to keep.
- **Slow down instead of stopping**: an account can be given a slow-down speed for when its quota is used up. It then keeps working at that speed until the monthly reset or more quota, and the member page, the apps' notice line and Telegram say so. With no slow-down speed an account stops as before.
- **Servers per account**: with several servers, an account (or an invite code) can be limited to some of them. By default it may use all of them, including ones added later. Member invite codes carry the inviter's servers and speed settings.
- **Traffic rate per server**: each joined server, and this one, can count its traffic at a rate (x2, x0.5, 0 = free), as airports do. Group names in subscriptions show it ("Tokyo x2").

**How speed limits work**
- Xray (Reality) and sing-box (TUIC) mark a limited account's connections and the kernel's traffic control (tc HTB with an ifb device for download) holds them to the speed. Other accounts are untouched.
- Hysteria 2 cannot limit one account, so a limited account gets no Hysteria 2 entries where limits work; Reality and TUIC stay.
- Container VPSes (OpenVZ, LXC) lack tc/ifb: the panel says so, the self-check reports it, and limited accounts run at full speed.
- Upgrade with the install command as usual: it also lets the Xray and TUIC services mark traffic. A server whose services cannot mark yet keeps limited accounts at full speed, and the self-check says how to fix it.

**Backup and restore**
- Backups carry the new account and invite fields and the rates; a restore checks them.

## 0.2.16

**Telegram**
- Pairing the bot works while the panel's command bot is already polling the same token: the panel remembers `/bind` messages it has seen for 15 minutes, so the pairing step no longer loses them to the other poller (Telegram's 409 "conflict"). `/bind@yourbot <code>` (the form Telegram fills in from the command menu) is accepted too.

**Subscriptions**
- Shadowrocket rules built from an upstream list skip domain entries with commas, spaces or other odd characters, which could otherwise add a rule of their own or an empty one.
- When only part of the rule lists could be fetched on first start, the rest are tried again every hour instead of waiting a day.

**Backup and restore**
- A restore checks every invite field that sign-up and the quota maths read (code, kind, quota, uses, valid until, status) and refuses a backup with a bad or duplicate code before anything is replaced. A good restore also forgets the old install's alert history.

**Abuse watch**
- Dozens of different hosts on one remote-login, file-share or database port (SSH, RDP, SMB, MySQL …) now count as a wide scan, not only hundreds of targets on many ports. Ordinary browsing on 443 does not. The Hysteria stream list is read with a 16 MB limit.

**App downloads**
- An installer shorter than its announced size is treated as a failed download, and a full disk while publishing leaves neither a half-published platform nor temp files behind; it is tried again later.

**Admin**
- `vps2vpn reset-password` refuses passwords over 128 characters and a blank or control-character username, so it cannot leave an admin that the sign-in page then refuses.
- Passwords and tokens with a lone surrogate character are a wrong answer, not an internal error.
- The client-update and IP-recheck jobs cannot run twice at once; the certificate-name cache also notices a certificate replaced on another disk.

## 0.2.15

**Telegram alerts**
- When Telegram does not answer (timeout, DNS, connection refused), alerts are held back for a minute instead of each one waiting out its own 10-second timeout in turn. Twenty accounts at 80% of their quota used to hold the 20-second quota and expiry pass for minutes. Held-back alerts are sent on a later round, like any failed one; a reply from Telegram (even a refusal or a rate limit) does not hold anything back.

**App reports**
- A line report from the app whose host has line breaks, spaces or control characters is refused: the host is quoted in the admin's alert, and such text could make it say something else.

## 0.2.14

**Accounting**
- After a restore, TUIC traffic that was still waiting to be split between users (connections that opened and closed between two samples) is dropped with the rest of the old accounts' counts, instead of going to whoever the backup gives the same account number (#106). A restore that fails keeps it.

**Access**
- When writing the new configs fails after an account was stopped (quota, expiry), the scheduler tries again with backoff (1, 2, 4 … 15 min) instead of waiting for the next unrelated change; until then the cores still let that account in.
- A device-limit pause no longer replaces an admin turning the account off at the same moment, which used to switch it back on by itself after 10 minutes.

**App downloads**
- An installer is sent from one open file, so a client update swapping in a newer one mid-request can no longer mix the size of one with the bytes of the other; links in the folder are not followed.
- Installers, signatures and the list of fetched files are kept private (0600) like the rest of `/var/lib/vps2vpn`, and each one is recorded as fetched as soon as it is published, so it is cleaned up later even if that round stopped early (PR #118).

**Panel**
- `/<panel path>` without the trailing slash redirects to it (the page's links only work there).
- Text that is not valid Unicode (a lone surrogate) is refused with 400 instead of an internal error; an admin username that is blank or has control characters is refused.
- The QR code image gets the same sandboxing header as the other SVGs; after an error mid-reply the connection is closed.
- A restored backup that lacks some keys (an older or hand-made one) gets them at once instead of at the next restart.

## 0.2.13

**Client app**
- Clash profiles carry the panel's certificate pin (`x-vps2vpn-pin`), so the vps2vpn app (1.0.10+) checks the panel with it when it reports a line or downloads an update, also on a subscription that is paused or has no nodes.
- The version the panel offers the apps is the newer of the one fetched from GitHub and one set by hand. A manual entry older than the fetched one no longer hides it (or its download link); a newer one wins without the fetched files.
- When one platform's installer fails to download or check, the others are still published.

**Connections and limits**
- Per-client connection limits and login rate limits count an IPv4 client reaching a dual-stack panel (`::ffff:1.2.3.4`) or with an IPv6 zone as the same client, not as a separate one.
- Addresses that embed a private IPv4 (IPv4-mapped, 6to4, Teredo, NAT64) count as private: they cannot be set as the Reality camouflage target or the Hysteria masquerade page, and are not taken for this server's public address when several servers join.
- Port hopping redirects only traffic arriving from outside the server, not the server's own local UDP.
- A request with a body the panel does not read gets its connection closed instead of the panel reading up to 8 MiB of it.
- Device limits count Xray clients connecting over IPv6 or as an IPv4-mapped address, which Xray's online list showed but the panel skipped.

**Accounts and invites**
- Deleting an account hands its share to invitees that still count against it (live, or paused for quota or devices) before expired ones.
- An expired account is not turned back on by approving a traffic request; an account without a traffic limit cannot request more.
- The Telegram `/users` list shows the quota an account can really use after what it shares with its invitees.
- Two admin 2FA enrollments at the same moment can no longer both pass the "2FA is already on" check: it is made under the 2FA lock.

**Background jobs**
- The public-IP check runs beside the 20-second traffic, quota and expiry pass instead of holding it up for its timeouts.
- TUIC without DNS-over-HTTPS resolves with the system resolver explicitly, as sing-box 1.14 requires.

**Subscriptions**
- A support URL with emoji or other non-BMP characters is kept; Facebook's and Instagram's in-app browsers ("MetaIAB") are no longer taken for a Clash Meta client.

**One-click deploy**
- The deployers remember the server's SSH key between runs next to the saved logins (Windows, macOS and Linux, in the same file), so a server whose key changed is refused with a hint (`ssh-keygen -R`, with the port) instead of trusted again; a records folder with spaces or `%` in its path works. The local deploy page no longer drops the connection on a token with non-ASCII characters. On Linux the subscription page opens with `xdg-open`.

## 0.2.12

**Sign-in**
- A sign-in, password change or 2FA disable that was still checking an old password when another request changed the password or 2FA no longer gets through: it is refused (409) instead of starting a session with credentials that no longer count, or putting back a password that was just replaced (#102, #110, #114).

**Restore**
- A backup the panel could not use is refused before anything is replaced: an unusable admin password hash, user name or 2FA secret (which would lock you out), request rows without numeric amounts, invite usage that is not a list of account numbers, or joined servers whose saved details fail the checks a sync makes (#101, #107, #109, #111).
- Shadowrocket subscriptions keep a restored account name, password or UUID with line breaks on one line instead of letting it add sections (#113).
- Traffic that was read from the cores but could not be saved yet is no longer billed after a restore to whoever the backup gives the same account number: the restore resets the cores' counters under the old accounts and drops what was pending. A restore that fails keeps it for the old account.

**Several servers**
- A joined server's TLS details may only carry the name, pin and certificate: other fields could replace a member's proxy password or host (#108). A joined server whose name is only line breaks or spaces is named "server" (#100).

**Client updates**
- When an earlier fetch got only some platforms' installers of the newest client (one had a bad signature, say), the missing ones are fetched on the next round instead of never (#117).

**Background jobs**
- A slow certificate renewal or Telegram backup upload no longer holds up the 20-second traffic, quota and expiry pass (#112).

## 0.2.11

**Client updates**
- The panel keeps the app installers members download at the newest vps2vpn client release by itself: every 6 hours it asks GitHub for the latest release and fetches the installer each platform updates itself from (the Windows setup program, an Android APK) with its `.sig`. It is published only when that is the release key's signature for it, the same check the app makes. Older copies it fetched itself are removed; installers you put in `/var/lib/vps2vpn/client` by hand stay. Settings → app updates → "Fetch the newest app from GitHub" turns it off. From client 1.0.9 the apps download a newer version in the background and install it with one tap.

**Accounting**
- Traffic read from Xray, Hysteria or TUIC (reading resets their counters) is no longer lost when the database write fails (locked, disk full): it is kept and billed with the next successful reading, once. Expiry and quotas are still enforced on a tick whose reading failed (#96).

**Several servers**
- A node whose answer has malformed server details or account mappings (a port that is not a number, a missing Reality key, a host with a line break, an ID like `"01"`) is refused before it is saved. It used to be stored and then break every subscription format for the accounts it served; now the node is marked failed and the last good details stay in use (#94; PR #98).

**Restore**
- A backup whose quota is an integer too large for a float (such as 2^1100) is refused with a clear message instead of an internal error (#95).

## 0.2.10

**Security**
- A panel with a trusted certificate (a domain with Let's Encrypt) no longer sends a subscription, with the account's proxy credentials, over plain HTTP: `http://` subscription links get a redirect to HTTPS first (apps follow it, so old links keep working). A self-signed panel still serves plain HTTP, which most apps need there (#84).
- Turning admin 2FA off and enrolling a new authenticator at the same moment can no longer leave 2FA silently off after the enrollment said it succeeded (#78).

**Restore**
- A backup whose panel or member-centre path is not a plain path segment (a number, a list, `../admin`, empty on a configured panel, or both the same) is refused before anything is replaced, instead of locking the admin out of the panel (#81, #82).
- Every user row of a backup is checked first as well: whole numbers within SQLite's range, finite quotas, text where text belongs. A row with `"expire_at": "not-a-number"` used to be stored as text and break that account's subscription on every request (#85).

**Robustness**
- Numbers like `1e400` or a 310-digit integer in a request answer 400 instead of 500 in batch creation, invites, member invite revoke, quota requests and the port, server cap and reset-day settings (#72, #74, #86; PRs #75, #79, #87).
- Several servers: a node answering an error as a JSON array or `null` no longer aborts the whole sync round, and node traffic counters that would not fit SQLite's 64-bit integers are refused (the node is marked failed, nothing is billed, the other nodes still sync) (#76, #77, #90; PRs #80, #83).
- Several servers: a node reporting the same account under two spellings of its ID (`"1"` and `"01"`) can no longer bill it twice; such an answer is refused like any malformed one. All traffic, the panel's own included, goes through one guarded write that keeps the counters exact whole numbers, and usage of an account deleted mid-count is dropped without losing everyone else's (#88; PR #83).

**Subscriptions**
- A joined server whose name contains a line break (it comes from the join code) can no longer add stray lines or sections to the Shadowrocket subscription; control characters in names become a space (#92; PR #93).

## 0.2.9

**Client updates**
- The panel serves the update signature `<installer>.sig` next to each installer in `/var/lib/vps2vpn/client` (at most 4 KB), and the settings page warns about installers that have none. From vps2vpn client 1.0.8 the app keeps an update only when it carries the release key's signature and is newer than the installed version, so a server that was tampered with cannot hand out a different installer. Copy the `.sig` files from the client's GitHub release along with the installers.

## 0.2.8

**For the owner**
- Telegram reminds you when an account ends: 3 days before and again the day before (working accounts only; extending it and letting it run out again reminds you again). New bot command `/expiring` lists accounts that end within 7 days or have used 80% of their quota.
- Day-scale reminders (account expiry, 80% of quota, VPS renewal) are remembered in the database, so an upgrade or restart no longer sends them again.

**Subscriptions**
- A working account that ends within 7 days or has used 90% of its quota (after what it shares with invitees) gets an `Announce` line in its app saying so (Happ, Hiddify, Streisand… show it), the same heads-up as on the member page.
- How often apps refresh the subscription (`Profile-Update-Interval`) is a setting now: 1–168 hours, default 12 as before.

**Correctness**
- The 80% quota reminder follows the account's own billing period (its reset day), not the calendar month, and a manual traffic reset or a quota change arms it again.
- An invitee of an "N days from first use" account that has not started yet gets the same countdown instead of never expiring.
- Approving a quota request that is still below what the account has used no longer switches it back on (it was switched off again a minute later, and so on).
- Device count: one phone on a dual-stack network, on the smart line, or rotating IPv6 privacy addresses counts once (IPv6 addresses are grouped by /64), so a device limit of 1 no longer pauses it and the abuse check no longer calls it a shared link.
- An account that shares part of its quota with invitees shows the quota it is actually cut off at in the apps (`Subscription-Userinfo`), not the full plan; one that shared all of it no longer shows as unlimited there, on its member page, or to an approved top-up that does not cover it.
- The server's monthly traffic (and its cap alerts) counts the physical network card only, as the provider bills it: Docker, WireGuard or tun links no longer count the same traffic twice, and one of them going away no longer looks like a reboot that adds everything since boot again.
- The Telegram settings list the `/expiring` command.
- "Too many devices" events are logged at most once an hour per account, so a warn-only limit no longer pushes every other event out of the log.
- One address can hold at most 16 of the panel's 128 connection slots, so a single client opening many slow connections cannot lock everyone else out (connections from the machine itself, such as a reverse proxy, are not capped).

**Security** (audit 2026-11-21)
- Sign-in lockout: logging in to a member account you own no longer resets the failure count, so it can no longer be used to keep guessing the admin password, another member's password or invite codes. Admin and member sign-ins are counted separately (members' typos never lock the admin out), and parallel guesses are counted as they start, so a burst of simultaneous requests gets 8 tries, not one per request thread.
- Changing the admin or a member password now checks the current one against the same lockout (a stolen session or a leaked subscription link could guess it without limit); an admin password over 128 characters, which sign-in refuses, can no longer be set.
- Turning admin 2FA on or off, and changing a member password, end every session including a stolen copy of the current cookie; the browser that made the change gets a new one.
- Request errors in the log no longer contain subscription tokens or the secret panel and member-centre paths.
- The member page's Content-Security-Policy also restricts `base-uri`, `form-action` and `object-src`.

**Docs**
- README rewritten for owners who share a server with family and friends: step-by-step quick start (ports, first login, 2FA), adding users and invites, which app to use on each platform, upgrade and rollback, several servers, the Telegram bot, and troubleshooting (blocked ports, certificates, traffic, AI check, lost password or 2FA).

**Performance** (measured with 500 accounts and a year of daily traffic)
- Shared quota is worked out from the account's own invite chain instead of loading every account: a subscription download is 7–19× faster, the member page about 10× faster.
- The admin panel refresh (`/api/state`), the once-a-minute quota/expiry check and `/expiring` build the invite index once instead of once per account (was O(n²)); the panel refresh no longer starts `openssl` each time to read the certificate names (cached until the file changes).
- Traffic readings are written in one batched statement, and lookups that only need ids or names no longer load full account rows.

**Installer**
- RHEL/Rocky/Alma 8 and openSUSE Leap 15, whose `python3` is 3.6, get a newer Python installed next to it; the panel service, the `vps2vpn` command and `restore.sh` run on the Python the installer chose.
- apt waits up to 5 minutes for the dpkg lock (unattended-upgrades on a VPS's first boot) instead of failing, keeps locally changed config files without asking, and never stops at needrestart's dialog.
- The installer's error messages are visible again: taking the install lock used to send every later error to `/dev/null`, so a failing install ended without a word. A failed package install says so too.
- `vps2vpn init` no longer crashes (and fails the install) on a system without `modprobe`, `sysctl` or `ss`; the installer also adds `kmod`, `procps`, `iproute2`, `findutils` and `useradd` where a minimal image lacks them.
- Debian 11 is past its end of life and its updates moved to archive.debian.org: when apt gets 404s there, the installer adds the archive as a package source once and retries.
- systemd older than 245 (RHEL/Rocky/Alma 8) no longer logs `ProtectClock` / `ProtectKernelLogs` as unknown settings in the units.
- An IPv6-only server that cannot download from GitHub is told why and what to do.

**CI**
- New `install-distros` job: the real `install.sh` in systemd containers of Debian 11/12, Ubuntu 20.04/22.04/24.04, AlmaLinux 9 and Rocky Linux 8 — fresh install, the panel answers on its port, the cores run unprivileged, an upgrade takes a snapshot and keeps the database, rollback, uninstall and reinstall (`tests/container_install.sh`, also runnable locally with Docker).

## 0.2.7

Review PRs #50, #52, #57, #58, #61, #62, #64, #66 and issues #67–#71.

**Security**
- A logged-in session can no longer replace an enrolled admin 2FA authenticator; turning 2FA off (which needs the password) comes first.
- Telegram: a malformed `getUpdates` record no longer kills the command thread, an absurd `update_id` cannot poison the polling cursor, and a rejected offset is reset instead of retried forever.

**Correctness**
- Bulk actions over 2000 IDs are refused with 400 instead of silently applying to the first 2000; an out-of-range number answers 400 instead of 500.
- Account expiry is bounded (up to 9999-12-31) before it reaches the database, and a bulk extend checks every account before changing any.
- Alert deduplication is per recipient: rebinding to a new chat no longer swallows the first warning, and two identical alerts at the same moment are sent once.
- The hourly forced speed check really runs, and is retried on the next tick when the monitor is busy.
- A `history.json` that is valid JSON but not a list no longer stops the scheduler from starting.
- Cold Shadowrocket rule requests no longer pile up behind one slow upstream fetch (which could exhaust the panel's request threads); they get the file or an immediate 503.

## 0.2.6

**Fewer disconnects**
- Adding a user (or switching one back on) no longer restarts Xray: the new users are handed to the running core through its API, so nobody else is disconnected. Any other change, a failed call, or removing/disabling a user still restarts it — Xray has no way to close a removed user's open connections, and a cut-off must really cut off.
- Traffic counted since the last reading is saved right before a core restarts instead of being lost, and counters are read every 20 s instead of every 60 s.
- A renewed certificate no longer restarts Hysteria 2 or TUIC: both pick up the new files for new connections by themselves (Hysteria re-reads them per handshake, sing-box watches the files).
- Hysteria 2 and TUIC restart only when their own config changed. (A non-ASCII certificate path no longer made TUIC restart on every apply.)

**Subscriptions**
- Apps the panel does not know by name (Happ, Streisand, V2Box…) get the share-link list instead of the web page; the page is shown only to clients that ask for HTML.
- Subscriptions carry `Profile-Title`, `Profile-Web-Page-Url` (the user's own page), an optional `Support-Url` (new setting: http(s) or tg:// link) and, for a stopped account, an `Announce` line saying why.
- A stopped account (quota used up, expired, paused for too many devices, or disabled) shows one dead entry named with the reason in every format, so the person sees why it stopped; traffic stays blocked and no server details are in it.
- The admin user list shows when each subscription was last downloaded and by which app.

**Install and upgrade**
- `install.sh` installs the latest tagged release instead of the tip of `main`, and checks the release's SHA-256 file before unpacking anything (a mismatch stops the install). Each release now carries a reproducible source tarball and its checksum. `V2V_REF=main` is the explicit, unverified development path.
- Every upgrade first saves a consistent copy of the database (SQLite online backup, integrity-checked) and the previous panel code; the last three are kept, and the one-line rollback command is printed. An upgrade never silently downgrades.

**Reliability**
- Rule mirror: a downloaded `.mrs` must be a complete Zstandard frame sequence and a `.srs` a complete zlib stream with a valid checksum (decoded in small pieces, never held in memory), so a cut-off download is not published (from #48). Any SRS version from 1 up is accepted, so a newer sing-box format is not refused.

## 0.2.5

Follow-up on the integrated review of all earlier audit reports, plus review PRs #9, #11, #12, #18, #20, #22, #24–#26, #30, #31, #34, #36, #39, #41–#44 and #46.

**Security**
- Telegram pairing: the panel shows a one-time `/bind` code; only the private chat whose own user sends it can become the alert and backup recipient (from #11). Bot commands are answered only in that private chat and only when the owner sent them, never from a group that happens to share the id (from #9).
- Joined servers learn each account's expiry date, so an expired account stops there too, even while the main server is unreachable.
- A sync round that was in flight while a backup was restored, or while a server was re-added with new credentials, drops its answers instead of billing traffic to whichever accounts the old ids now name.
- The health check says plainly when subscription links use plain HTTP (self-signed certificate), and how to get them encrypted.
- Switching the Telegram bot off (or to another chat) also stops commands already in progress: no reply, backup or remaining text goes out under the old setting (from #26).
- The main server re-checks a joined server's DNS name on every sync and connects only to the public addresses it checked, so a name that later points inside the network is refused; a node's refusal or malformed answer is no longer taken as a successful sync (from #24).
- Changing a subscription link (by the admin, in bulk, or by the member) also ends every member-centre login made with the old one, so a leaked link cannot keep a session open; a member who changes it from the member centre stays logged in with a new session (from #46).
- **Upgrade note:** a Telegram recipient saved by an older version (or restored from a backup) is no longer trusted on its own: alerts, backups and bot commands pause until you send the panel's `/bind` command once. The System page says so; the saved bot token can be reused (from #36).
- Turning a user or a joined server off with `"enabled": "false"` (or any text) now really turns it off; values that are neither true nor false are refused with a 400 (from #31).
- Bulk actions apply once per account even when an id is listed twice (no double quota or expiry), and refuse an id list that is not an array of whole numbers (from #34).

**Reliability**
- Switching a protocol back on starts its service even when its config did not change, and a service that fails to start is reported and retried instead of shown as fine.
- TUIC traffic: a missed reading no longer loses the traffic in between, rounding leftovers are carried instead of dropped, and malformed numbers from any core are ignored instead of stopping the count (or billing negative traffic).
- Certificates: the key and certificate are installed as a pair (the old key is put back if the certificate cannot be written), a certificate from an already-finished ACME order that does not fit the new key is refused, and a self-signed certificate whose key went missing is recreated.
- Rule mirror: truncated downloads and HTTP-200 error pages are no longer published as rule sets (from #12), and a first Shadowrocket request that converts to nothing is not cached as an empty rule set (from #25).
- Monitor: the bandwidth probe counts only a complete, uncompressed payload (from #18); a damaged history or AI-check file is skipped row by row instead of breaking the page (from #22); one malformed stream in the abuse scan no longer hides all the others (from #20).
- Online-user and TUIC traffic counting skip malformed records from Hysteria and sing-box instead of stopping (an oversized or non-ASCII account tag included), and a malformed connection list no longer resets the traffic baseline (from #30).
- Sync: a node answer must say `ok: true` (every version since 0.2.0 does), and a join code or saved node address with a broken or zero port is refused instead of failing later (from #43, #44).
- The abuse scan treats a malformed Hysteria or TUIC stream list as "not measured" instead of as zero streams (from #42).
- Rule mirror: a `.mrs` file must start with a Zstandard frame and a `.srs` file with `SRS`, so a plain-text HTTP-200 error page can no longer replace a good rule set (from #39).
- Client updates: the panel also recognises the client's current file names (`vps2vpn-dev-1.0.4-…-windows-amd64-setup.exe`, nightly and `rs` builds), picks one default file per system, and orders versions correctly (1.0.4 above 1.0.4-nightly, rs.10 above rs.2) (from #41).
- QR codes refuse text that does not fit instead of cutting the link short; the invite "revoke" button works again; with no users, configs no longer change (and restart the cores) on every apply; the "server unreachable" alert is sent outside the database transaction.

## 0.2.4

Review of the outside fixes proposed for 0.2.3 (#5–#8): taken where they hold up, adjusted where they did not.

**Security**
- A server whose protocols are all switched off no longer hands out subscriptions that quietly fall back to a direct connection: Clash, sing-box and Shadowrocket profiles then block traffic instead (checked with the real mihomo and sing-box).
- Joined servers refuse a damaged account list from the main server as a whole, instead of reading its bad rows as deletions; the update is one transaction, and the main server is told why (HTTP 400).
- A Let's Encrypt certificate only counts as trusted when its chain verifies against the system roots and the key matches.
- The public-IP lookup only accepts a public address of the right family.
- Telegram: the alert chat is chosen from private chats first (not a group the bot sits in), and alerts and backups always go to the chat set *now*, even from a job that started before you changed or switched it off.
- When reloading the cores fails, it is retried (1 min, then up to every 15 min) so a disabled account cannot keep connecting until the next change.
- Two installs started at once (a retried or double-clicked deploy) now run one after the other.
- Port-hopping rules file and the AI check result are no longer world-readable.

**Reliability**
- Speed test: Cloudflare's download test is rate-limited and refused from some data centres, which showed as "0 Mb". The test now moves on to other public test files, also when a source breaks off mid-test.
- Not taken from the review: switching off Xray's sniffed destination. Apps that resolve names on the phone (often with tampered DNS) rely on it to reach Google and others; spoofed names are already resolved on the server and stopped by the private-address block.

**Tests and CI**
- CI installs the way the one-click deployers do, measures speed against a local test source and prints service logs on failure; all five jobs are green again.

## 0.2.3

Fixes from a third outside code review (on 0.2.2).

**Security**
- One-click deployers only open links of known kinds (vps2vpn://, clash://, hiddify://, sing-box://, shadowrocket://, http(s)). A hostile server can no longer make your computer open a file or script, and the deploy page no longer renders unchecked links.
- The browser deployer remembers each server's SSH fingerprint (in your vps2vpn folder). If a server's identity changes it stops and explains what to do; after reinstalling a server's system, that is expected.
- Windows deployer starts PowerShell by its full path.
- Users cannot reach the server's own private addresses (cloud metadata, local services) through the proxy, even with a fake domain name.
- When every account is disabled, nobody can still use the TUIC line, and Hysteria 2 no longer crash-loops.
- Requests: conflicting or malformed length headers, endless trailers and huge passwords are refused early; at most 128 connections at once.
- 2FA codes cannot be reused; failed attempts from one IPv6 network are counted together; CSV export is safe to open in spreadsheets.
- Invites: paused accounts and multi-level invites can no longer be used to recycle quota; an unused invite code is no longer voided by the inviter spending their kept 1 GB.

**Reliability**
- Port-hopping firewall rules and BBR now survive a reboot (checked on a real server).
- Certificates: IPv6 addresses and full-chain certificates are matched correctly.
- sing-box subscriptions: port hopping no longer conflicts with the main port.
- Cores start on servers without IPv6. Hysteria 2 always uses BBR (clients cannot demand a fixed send rate).
- Online count, monitoring and config reloads no longer block each other; the scheduler is not confused by clock changes.
- Database indexes; restored backups no longer keep old sessions or traffic history.
- Installer: works with SELinux, XFS/Btrfs swap and RHEL's curl; a failed upgrade puts the previous version back.
- Panel: fixed a chart that kept redrawing forever, date off-by-one, a crash when the session expired, and missing sign-out / theme on phones.
- The member API also answers download requests over plain http with 426 (with an Upgrade header), and download links are https.

## 0.2.2

Fixes from a second outside code review.

**Security**
- Panel API: a fixed list of endpoints, each with its allowed methods (anything else is 404 / 405). The user list no longer sends account secrets to the browser.
- Request bodies: Content-Length and chunk sizes are checked strictly; a bad size is a 400 instead of an error.
- Login lockout counts are safe under parallel requests. Changing the admin or a member password, or restoring a backup, signs out other sessions.
- Firewall rules are replaced in one step (no open moment), and only apply to outside traffic.
- Cluster join: a join code without a pinned certificate is no longer tried over an unverified connection; sync requests are handled one at a time.
- Certificate fingerprints read only the server's own certificate; the public-IP lookup uses verified TLS; Telegram bot tokens are hidden in logs.
- Database: busy timeout, transactions for multi-step changes, and a whitelist for imported columns.

**Reliability**
- Settings and config files are written atomically. Rule downloads fall back to a second mirror.
- Quota requests are charged correctly; invite limits count codes already used.
- Hysteria 2 online counts fixed; QUIC buffer sizes follow the server's memory.
- Subscriptions: empty groups fall back cleanly, duplicate names are avoided, Shadowrocket labels are escaped, and sing-box DNS rules only name rule sets that exist.
- Panel: dates shown in local time, search works with Chinese input methods, Escape closes dialogs once.
- Installer and deployer: small fixes (a shell variable name clash; a deploy is only "ok" when the panel check actually ran).

## 0.2.1

- Fixed: with the same line failing on several servers, one server recovering cleared the others' reports; reports are now kept per account and server (alerts still count each account once). At most 64 servers per account and line.
- The member API (`/s/<token>/api/me`, `/api/report`) answers a plain-http request carrying a valid token with 426 "https_required", so the app no longer mistakes an http subscription link for a changed link. Wrong tokens still get the ordinary 404.

## 0.2.0

**AI zone (for Claude / ChatGPT / Gemini users)**
- AI availability check, run from the server: claude.ai, the Claude API, ChatGPT and Gemini, each reported as works / region blocked / unreachable, plus the address's city, network owner and type (data centre, home broadband, mobile). Implemented in Python (`vps2vpn/aicheck.py`); no third-party scripts are run.
- The deployers show the result when they finish ("Claude ✓  ChatGPT ✓  Gemini ✓"); the panel has an "AI availability" card with "check again"; Telegram `/ai`.
- Checked again daily; a change (for example Claude stops working from this server) is sent to Telegram.
- Subscriptions route Claude / Anthropic, OpenAI, Gemini / AI Studio, Grok and Perplexity domains to the "AI" group ahead of everything else. With several servers, the AI group starts on the server with the best AI result, so AI traffic stays on one address instead of following "Auto".
- A one-click deploy names the server after its city ("悉尼"), so app entries read "悉尼 Hysteria2". A second server joins the first under that name.
- README: notes for Claude users (choosing a region, keeping one exit, Claude Code behind a proxy).
- The Mac deployer (also without Python) shows the AI result too.
- Fixed: two servers in the same city both got the same name, which made Clash reject the subscription; the second is now "悉尼 2" (also when renaming in the panel).
- README: "before you buy a server" (system, region for speed vs. for AI, traffic, key file, firewall).
- The panel accepts request bodies sent in chunks (Transfer-Encoding: chunked), as the Dart client sends them.
- Verified from zero: two fresh Ubuntu 24.04 machines deployed with the one-click tool, the second joined to the first automatically; all ports, the AI check, the health check and the merged subscription were correct.

**Truly one click**
- The deployers (Windows window, browser page, Mac/Linux) finish the setup themselves: the admin login and the first account are created on the server (`vps2vpn init --auto`, `V2V_AUTO=1`), no setup link to open.
- They find the VPN app on the computer (Clash Verge, FlClash, Mihomo Party, Clash Nyanpasu, Hiddify...) from the registered `clash://` link handler and open it with the subscription; without one they link to the Clash Verge Rev download. A QR code covers phones.
- Firewall check from the owner's computer: TCP connect to the panel and REALITY ports, and a QUIC version-negotiation probe for Hysteria 2 and TUIC (proves UDP gets through). Blocked ports come with the cloud's own instructions and a "check again" button.
- Each server's login is saved only on that computer (`~/vps2vpn/<server>.json`, private to the user); an upgrade keeps the saved password. The installer hands the result over in one line that is never shown.
- Second server: choose "add to <first server>" and the deployer signs in to the first panel (pinned certificate, or a publicly trusted one) and adds the new server. With 2FA on, it shows the join code to paste instead.
- Fixed: on a server still using its self-signed certificate, the join code pointed at http:// and was rejected as damaged.
- Fixed: the Windows deployer could read an empty exit code from ssh.

**Owner chores**
- VPS renewal reminder: enter the date the plan must be renewed (and where); Telegram reminds you 7, 3 and 1 days before and on the day, and the overview shows it.
- Lines the apps cannot reach: the vps2vpn app reports a line that keeps failing (`POST /s/<link>/api/report`, one vote per account, kept 24 hours, cleared when it works again). The overview names the line and how many accounts reported it, Telegram is told from two accounts on.
- "Use another port": moves REALITY, Hysteria 2 or TUIC to a fresh random port (outside the hopping range), opens it in ufw / firewalld and restarts the core, from the alert or from Settings.
- The member API (`/api/me`, also through the subscription link) includes the last AI check, so the app can show "Claude ✓ ChatGPT ✓" for the server.
- App updates from your own server: put the vps2vpn installers in `/var/lib/vps2vpn/client` (or enter a version and link in Settings) and `/api/me` offers the newest one; the app shows "new version" and opens the download in the browser. Downloads go through a valid subscription link only.

**Managing many users, like the mature panels**
- User list: filters (online, active, paused, expiring within 7 days, almost used up) with counts, sorting (order added, name, usage, expiry, last seen), multi-select with bulk enable / pause / extend / add GB / reset / new links / delete.
- Add many accounts at once (prefix-01, prefix-02 ...), export all users as CSV (opens in Excel).
- Device limit per user: over the limit, the account is paused for 10 minutes (or only reported, as you choose); events are logged with the addresses.
- Lifetime that starts on first use ("30 days from the first connection").
- Custom routing: your own direct / proxy / block domain lists, ahead of the built-in rules, in Clash, sing-box and Shadowrocket subscriptions.

**Security**
- Optional two-step sign-in (TOTP, any authenticator app), set up by scanning a QR code; turning it off needs the password.
- Sign-in history (time, address, device, success / wrong password / wrong code) and "sign out all other devices".

**Telegram**
- Bot commands from your own chat: /status, /users, /user NAME, /doctor, /backup. Other chats are ignored, and messages sent before the panel started are never acted on.
- The daily backup is also sent to Telegram (can be turned off).

**Overview**
- 24-hour server CPU, memory and network charts (5-minute averages, kept across restarts).

**Polish**
- Phone layout: panel titles no longer squeeze, the bulk bar sits above the tab bar, the 2FA screen stacks.
- Auto-refresh no longer replays the page animation every 5 seconds.
- The health-check card shows what it is for before the first run; the multi-server page says plainly that a single server can ignore it.

**Three protocols again**
- TUIC v5 is back (served by sing-box v1.14.4, hash-pinned), next to Hysteria 2 and VLESS + REALITY. Same per-user credentials; on/off and port in the panel; in Clash and sing-box subscriptions (pinned like Hysteria while the certificate is self-signed; share links list it only with a trusted certificate). Per-user TUIC traffic is measured from sing-box's connection list, with short-lived connections credited from the server totals.
- Paused users no longer receive any node (the TUIC entry is withheld too).

**Panel rebuilt on the original console's design system**
- Same tokens, components and canvas charts as the existing admin console: sidebar, live throughput, 30-day bars, service status, user drawer with QR / one-tap import / usage ring, light-dark-system theme, phone tab bar.

**Fixed**
- Found on a real VPS (AWS Lightsail, Ubuntu 24.04, 1 GB): a fresh install never started its proxies. The config was checked under a `.check` file name, which Xray refuses, so no config was written. The check file now ends in `.json`, and one rejected config no longer blocks the other cores.
- Buttons that POST without the server reading the body ("check now", "scan now") had their reply lost on real networks (connection reset). Every request body is now read before replying.
- Redeploying over a finished install printed the first-time setup link again, and the Windows / macOS deployers reported it as a failure. It now says the install is up to date and shows the panel address.
- `tools/bench.py` could not read Clash subscriptions that start with a comment line.
- The database is owner-only (600) as well as its directory.
- Two registrations racing for the last use of an invite code could both succeed; invite, register, request and approve steps now run one at a time.
- A node joined to two main servers would delete the other's accounts every minute; a node now belongs to one main server until its join code is renewed. Malformed credentials from a main server are skipped instead of breaking the cores.
- Typing a non-number as quota or server cap could silently mean "unlimited"; it is now refused.
- Renaming a user could create two accounts whose names differ only in case (member login is case-insensitive).
- Member login takes the same time whether or not the name exists.
- Every confirmation dialog showed a stray "null".
- Error messages from the server are shown in Chinese on Chinese pages.
- Extending an account's expiry also extends the accounts carved from its quota.
- After a certificate renewal that keeps the same file (IP certificates, every few days) Hysteria and TUIC are restarted so they stop serving the old certificate.

**Easier**
- The installer recognises AWS Lightsail / EC2, Oracle, Google Cloud, Azure, Alibaba and Tencent Cloud and says exactly where in that console to open the firewall.
- Windows deployer that needs nothing installed (`deploy-windows.bat` opens a window; uses Windows' own PowerShell, tar and ssh). Drop a key file or the whole `.ssh` folder on it, or type the password.
- macOS / Linux deployer `deploy-mac.command` (drag the key file into Terminal).
- Ports already in use (nginx, another panel) are detected on first install; vps2vpn moves to a free port and says who held it.
- Small servers get 1 GB swap; time sync is switched on; a failed upgrade rolls back to the previous version.

**Keeps itself running**
- Health check ("一键体检" in the panel, `vps2vpn doctor` on the server): services, camouflage site, Hysteria API, UDP port owner, port hopping, certificate, BBR, UDP buffers, clock, public address, internet access, disk, memory, core version, rule mirror; each failure comes with a fix.
- Watchdog restarts a dead core every 5 minutes at most.
- Public IP changes are followed automatically after two consecutive sightings (subscriptions, certificate and cores updated).
- Daily backups in `/var/lib/vps2vpn/backups`, 14 kept; `vps2vpn backup`.
- Optional Telegram alerts: 80 % quota, user paused, core down, IP changed, certificate renewal failing.
- Optional IPv6 entries in subscriptions.

**Faster**
- Server-side DNS adapts: encrypted DNS only when the resolver is reachable from the server, otherwise the system resolver. On a host where DoH is blocked, median fresh-request latency over REALITY went from 8.3 s to 0.38 s.
- `vps2vpn bench` (server) and `tools/bench.py` (your computer): latency median/p90 with fresh handshakes, 1- and 4-connection download, upload, direct baseline, JSON output.

**Members and invites** (ported from legend)
- Member centre at a private path and on every subscription link opened in a browser: usage ring, 30-day history, one-tap import (Clash, sing-box, Shadowrocket), QR, password change.
- Invite codes: admin codes (own quota and lifetime) and member codes that carve quota from the inviter, with limits on live codes, uses and validity; registration with `#register=CODE`.
- Quota requests from members, approved or rejected in the panel; approval re-enables a paused user.
- Admin notice on every member page; members see why they are paused, when they are about to expire or run out, and can replace a leaked subscription link themselves.

**Shadowrocket**
- Native Shadowrocket config (`?format=shadowrocket`) with the same rule sets as Clash, converted on the server (`/rules/*.list`), and a `shadowrocket://` import link.

**Watching**
- Online users and device count for all three protocols.
- Site monitor every 5 minutes: GitHub, YouTube, ChatGPT (with region check), Google, X, Telegram over IPv4/IPv6, plus a download speed test; 24 h history.
- Abuse guard (observes only, never pauses): scanning/relay pattern, link shared by many addresses, mail spam; event log and Telegram.
- Server monthly traffic with a cap and reset day, 80 % / 100 % alerts.

**Several servers, one subscription**
- Join another vps2vpn with a join code (certificate-pinned HTTPS). Users are pushed every minute, traffic comes back and counts toward the same quota; each server gets its own nodes and fallback group.

**Units**
- All sizes in the panel use 1 GB = 1024³ bytes, the same unit as quota fields.

**Quality**
- Verified on a real VPS: full acceptance 47/47 (including reinstall and uninstall + reinstall), and 27 live checks of members, bulk actions, batch creation, CSV export, custom routing, 2FA setup, sign-in history, invites, subscriptions, Shadowrocket rules, site monitor and abuse watch.
- 57 offline tests, 28 end-to-end checks with real cores and clients, `tests/vps_acceptance.sh` for a real server, GitHub Actions workflow (unit on 3.8/3.12, shellcheck, Linux e2e, real install + acceptance).

## 0.1.0

First version: one-command install, setup wizard, Hysteria 2 + VLESS/REALITY, multi-user quotas, Let's Encrypt IP certificates, subscriptions for Clash/mihomo, Shadowrocket, sing-box, Hiddify and v2rayN/NG, mirrored rule sets, automatic network tuning.
