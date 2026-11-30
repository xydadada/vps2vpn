# 当前状态（服务端）

最后更新：2026-11-30（最后核对的 commit：main `87685ce3d1f6da812cecaf6000a2dd0a150e4b92`）。当前状态、待办和发版步骤只写在这里；规矩在 `AGENTS.md`，目标在 `docs/goals.md`，做完的事和旧记录在 `HISTORY.md`。客户端的对应文件是 `xydadada/vps2vpn-client` 的 `STATUS.md`。

**接手第一步**：先 `git log origin/main` 和 `git ls-remote --heads origin`，和本页写的 commit、分支对一遍。对不上就说明本页过期了，先按仓库实际情况改本页，再干活。

## 1. 当前状态（2026-11-30）

- **Latest：v0.2.54**（tag 指向 `b665f4b`，2026-11-30 发布，release run 46385524703）。内容是 PR #263 和 #266：第二轮安全审查和剩下的外部审查 issue，详见 `CHANGELOG.md`。上一版 v0.2.53（`1e090c0`）。
- 发版时 `install-distros` 的「verified release download」曾两次失败：容器里匿名调 GitHub 接口被限流时，`install.sh` 退回 `PINNED_TAG`，而版本提交到打 tag 之间这个版本还没发布。现在测试用 workflow 的 token 在宿主机查最新已发布版本再交给容器。
- **测试服务器**（13.210.127.225）：2026-11-30 09:06 UTC 升到 0.2.54。升级前备份 `backups/vps2vpn-20261130.json`，回滚快照 `upgrade-snapshots/20261130-090622-v0.2.53`；doctor 19/19；客户端文件夹是 1.0.36（setup.exe 的 sha256 和发布的 SHA256SUMS 一致）。
- 当前优先级（2026-11-29 定，见 `docs/goals.md`）：发版收口之后回到会员中心和管理面板的细节打磨（清单在 `docs/admin-review.md`）。外部审查只接 P1（安全、隐私、发布可信）。

### 进行中的分支（开工先登记，收工更新）

规则：开一个新分支前，在这张表里加一行（分支、谁在做、对应 issue、状态）；合入或判定不用后改状态，标「可以删」。不在表里的分支一律当作外部提交，先审再说，不直接合。

| 分支 | 谁在做 | 对应 | 状态 |
|---|---|---|---|
| `ext/2026-11-30-empty-network-sample` | 外部审查 | #202，配套 #273 的空样本验收 | 保留月流量的最后有效基线；3 项回归红转绿，完整 1008 项通过（14 跳过），待审 |
| `wip/20261128-review-fixes` | 维护者 | #163 #164 #166 #170–#173 | 已在 0.2.53 里，可以删 |
| `wip/20261129-*` 四个分支 | 外部 Agent | 见 PR #263 | 内容已由 #263 cherry-pick 进 main，可以删 |
| 其余 `fix/*`、`docs/*`、`security/*`、`ui/*` 分支 | 未登记（多半是外部 AI） | 未知 | 没审，按下面待办的优先级逐个核对 |

- **下一步**：确认 main 的 `test` 全绿，按第 2 节发 0.2.54；然后按第 3 节待办往下做。

## 2. 怎么测试、怎么发版

离线测试（Windows 上要先指定 bash）：

```
PYTHONIOENCODING=utf-8 V2V_TEST_BASH="C:\Program Files\Git\usr\bin\bash.exe" python -m unittest discover -s tests -t . -v
```

发版步骤：
1. 改 `CHANGELOG.md`、`vps2vpn/__init__.py` 的 `VERSION`、`install.sh` 的 `PINNED_TAG`，以及 README 中英文两处测试数量。
2. 提交时只 add 自己改的文件。
3. 先 `git push origin main`，等 `test` workflow 全绿（容器里的安装和卸载只有 CI 能测）。
4. 再 `git tag vX.Y.Z && git push origin vX.Y.Z`，等 `release` workflow 通过。自 0.2.51 起，`release` 先调用 `test.yml`，在 tag 指向的提交上重跑完整测试；`source` 通过 `needs: tests` 等测试成功后才发布。第 3 步仍要做：先确认主分支测试通过，再打 tag。
5. 用 `gh release edit vX.Y.Z --notes-file 说明.md` 写中英双语说明。
6. 用 `gh api repos/xydadada/vps2vpn/releases/latest` 确认它是 Latest。

客户端更新签名：Ed25519，签的是 `"vps2vpn-update-v1\n<文件名>\n<sha256>\n<大小>\n"` 这段文字，`.sig` 里是 64 字节签名的 base64。公钥写在客户端源码里。**私钥不进任何仓库，不经用户同意不轮换。**

## 3. 待办（按优先级）

离线审查包（2026-11-27，基于 v0.2.52，标为不可信）**不在仓库里**，是维护者电脑上的一个本地 zip。下面括号里是它的目录名。只能当参考读，不运行里面的脚本，不整包 apply。每一项都要先确认问题在当前代码上还存在。

1. **0.2.54 已发**：关掉 #263 里写到的 issue（没关的）。
2. **剩下的 PR**：#165（文档，可以原样合）、#169（协议说明：混淆需要 UDP 这一点要合，面板文案建议改成不绝对但直白的说法）、#167（测速：bench.py 记录来源的部分可以合，`--compare` 和研究文档不合）。
3. **logic-review-2**（logic-review-2/）：B2-01 到 B2-18。其中 B2-16 和 #172 重复，B2-07 和 #173 重复，合并时以 wip 分支的版本为准。
4. **perf-review**（perf-review/）：数据库清理、api/me 的版本号缓存、多服务器同步并行、`MALLOC_ARENA_MAX`。`xrayapi.py`（自己实现的 gRPC 客户端）风险较高，用户少时收益不大，建议最后再做。它列出的最重要的未修项是：同时生成订阅的数量没有上限，内存会被撑爆。
5. **ui-combined**（ui-combined/，0.2.53 面板 P2/P3，基于 r5-bad-node、admin-p2、p3-layout、p3-35-41；审查结论在 code-review/）：可以合并，但和 0.2.52 已做的文案有重叠，要再审一遍、补截图。
6. **r5-bad-node、hysteria-only**（同名目录）：审过，可以合并，还需要再核对并补测试。
7. **test-coverage、test-coverage-frontend**（同名目录）：只加测试，合并前先确认在当前代码上都能通过。
8. **R 系列**（R-design/、R-1、R-4、R-7、R-8-server-end-date、R-13、entry-server/）：新功能，没开始做。R-7 有 2 个中等问题没修（容器 VPS 和轮换的 IPv6 临时地址会误报）；R-4、R-13 没审过；R-4 会把服务器 IP 发给第三方 Globalping，做之前要问用户。R-13 的客户端部分在客户端仓库做。

9. **用词**：服务端代码里还有几处「账户」（`cluster.py`、`jobs.py`、`web.py`），按 `docs/wording.md` 改成「账号」，改前截图核对。

10. **之前计划里还有效的事**：
   - 入口服务器（`docs/phase2-api.md` 6.1）和每台设备单独的凭据（2.5）：都要用户拍板。离线包的 entry-server/ 已有一个最小版实现，见第 8 项。选项：
     - 入口服务器：A 不做（被绕路的用户手动选别的服务器）；B 最小版（固定端口转发，只转 IPv4，不转端口跳跃，订阅里加「<目标服务器>（移动优化）」，目标服务器按来源 IP 算的功能要排除入口 IP；legend 上实测移动延迟从约 200 ms 降到 77–100 ms）；C 完整版（TCP 和 UDP 都转、含端口跳跃，入口有自己的倍率和到期，要另借同机房机器测）。
     - 每台设备单独凭据：A 不做（软踢加换链接，页面已写明）；B 做（每台 vps2vpn 客户端首次报到领一套凭据，踢一台就作废它那套；代价是核心里的用户数按设备翻倍、流量按设备汇总、`max_ips` 要重新定义，第三方软件和老客户端仍踢不掉）。
   - 在真实服务器上测降速，以及只开 Hysteria 的服务器：限速账号仍能用、只是不限速；降速账号在那台上应该被关掉。
   - 安卓正式包：客户端真机测试通过、签名核对过之后，再在服务端配置里加上 `files.android` 的文件名。
   - 用户正在用的旧系统：只能看不能动，不主动提议迁移（见 `docs/goals.md`）。`tools/legend_import.py` 和 `docs/move-main-server.md` 保持可用，迁移的历史记录在 `HISTORY.md`。
   - 在 GCP 上装一次，跑 `vps2vpn doctor`，确认核心自己的 DNS（169.254.169.254）没被挡（原业务逻辑审查 R-6，没实测过）。
   - 新手走查还没走完的部分（成员页邀请和加流量流程、管理面板服务器 / 设置 / 集群页、手机和英文布局、真实全新服务器部署），详情在 `HISTORY.md`。是否继续由用户决定。
