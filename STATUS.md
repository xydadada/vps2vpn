# 当前状态（服务端）

最后更新：2026-12-06（最后核对的 commit：main `b923fd6`）。当前状态、待办和发版步骤只写在这里；规矩在 `AGENTS.md`，目标在 `docs/goals.md`，做完的事和旧记录在 `HISTORY.md`。客户端的对应文件是 `xydadada/vps2vpn-client` 的 `STATUS.md`。

**接手第一步**：先 `git log origin/main` 和 `git ls-remote --heads origin`，和本页写的 commit、分支对一遍。对不上就说明本页过期了，先按仓库实际情况改本页，再干活。

## 1. 当前状态（2026-12-06）

- **Latest：v0.2.55**（tag 指向 `099232c`，2026-12-03 发布）。0.2.56 准备了版本号但**没有打 tag**；测试服务器跑的 main 已经自称 0.2.56，所以下一版直接发 **v0.2.57**，内容是 `CHANGELOG.md` 的 0.2.57 和 0.2.56 两节（面板一键升级、自动修复、时间实测、面板升级验 Ed25519 签名 #385、升级只重启有变化的内核 #388、R-13 服务器之间只故障切换 #390、可靠性 #387、产品逻辑 #392、升级回滚说明 #396、备份要再输密码 #395、登录凭据只存哈希 #398、容器 VPS 和 nftables #391）。发版说明草稿在项目文件 `release/vps2vpn-v0.2.57-notes.md`，发版清单在 `release/checklist-2026-12-06.md`。
- **测试服务器**（地址只写在用户电脑上，不进仓库）：2026-12-04 升到 main `bc8e47b` 并验证通过。改动前先 `sudo vps2vpn backup`。
- **面板一键升级已在测试服务器上验证（2026-12-06）**：用本地模拟的版本（只替换 GitHub 下载，其余全是真流程，经面板 `/api/upgrade` 发起）跑了两轮：正常升级约 31–36 秒、面板中断不到 5 秒；故意做坏的版本自动回滚并在面板记录失败；签名不对的版本被拒；只换面板版本时三个核心不重启（#388，PID 不变、在线连接不断）。测试工具在用户电脑 `C:\actions-runner\vps2vpn-lab\upgrade-e2e\`（不进仓库），以后发版前可重跑。0.2.57 正式发版后，在测试服务器上用面板一键升级到 GitHub 上真正的 0.2.57，确认下载、SHA256 和签名链路。
- 当前方向（2026-12-04 用户）：把服务端「傻瓜式」做到极致，新手全程不用碰命令行。

### 进行中的分支（开工先登记，收工更新）

规则：开一个新分支前，在这张表里加一行（分支、谁在做、对应 issue、状态）；合入或判定不用后改状态，标「可以删」。不在表里的分支一律当作外部提交，先审再说，不直接合。

| 分支 | 谁在做 | 对应 | 状态 |
|---|---|---|---|
| `wip/20261128-review-fixes` | 维护者 | #163 #164 #166 #170–#173 | 已在 0.2.53 里，可以删 |
| `wip/20261129-*` 四个分支 | 外部 Agent | 见 PR #263 | 内容已由 #263 cherry-pick 进 main，可以删 |
| `claude/project-thread-vfg26r` | 维护者（「傻瓜式做到极致」线程） | #378 #380 已合；0.2.56 版本号提交 | 进行中 |
| `claude/project-thread-wamtwf` | 维护者（「理顺产品业务逻辑」线程） | 业务逻辑审查 2026-12-06（会员中心剩余、本期加流量、Telegram 批准、子服务器本机账号）；客户端部分另开 PR | #392 合入后可以删 |
| `claude/project-thread-c0acjq` | 维护者（「排查兼容性和分流逻辑」线程） | HISTORY R-13 服务端部分 | #390 已合，可以删 |
| `claude/project-thread-5ial0z-upgrade-restart` | 维护者（「服务端稳定性和性能」线程） | 升级后只重启有变化的内核 | #388 已合，可以删 |
| `claude/project-thread-5ial0z` | 维护者（「服务端稳定性和性能」线程） | #384、离线 perf-review 的多服务器并行同步和数据库清理 | #387 已合，可以删 |
| `claude/project-thread-b1wj7s` | 维护者（「加固服务端安全」线程） | #385、#395 和登录凭据只存哈希都已合 | 可以删 |
| `claude/project-thread-urc2p4` | 维护者（「补齐测试和自动构建」线程） | CI 加 ruff 静态检查、dependabot（只管 Actions） | 进行中，PR 合入后可以删 |
| `claude/project-thread-1hbgan` | 维护者（「准备发新版本」线程） | 0.2.57 版本号、CHANGELOG、`release-key` 检查 | PR 合入后可以删 |
| `claude/project-thread-3upwfj` | 维护者（「提升服务端安装兼容性」线程） | 容器沙箱、nftables 防火墙、发行版矩阵 | 进行中 |
| 其余 `fix/*`、`docs/*`、`security/*`、`ui/*` 分支 | 未登记（多半是外部 AI） | 未知 | 没审，按下面待办的优先级逐个核对 |

- **下一步**：版本号提交合入 main、`test` 和 `release-key` 两个 workflow 全绿后，按第 2 节打 tag v0.2.57；然后在测试服务器上用面板一键升级到 0.2.57（测试服务器上的版本早于 #385 的话，这一次只验 SHA256，从 0.2.57 往后的升级才验签名）。

## 2. 怎么测试、怎么发版

离线测试（Windows 上要先指定 bash）：

```
PYTHONIOENCODING=utf-8 V2V_TEST_BASH="C:\Program Files\Git\usr\bin\bash.exe" python -m unittest discover -s tests -t . -v
```

发版步骤：
1. 改 `CHANGELOG.md`、`vps2vpn/__init__.py` 的 `VERSION`、`install.sh` 的 `PINNED_TAG`，以及 README 中英文两处测试数量。
2. 提交时只 add 自己改的文件。
3. 先 `git push origin main`，等 `test` workflow 全绿（容器里的安装和卸载只有 CI 能测）。再看 `release-key` workflow（改了 `upgrade.py`、`clientsync.py` 或发版 workflow 时推 main 自动跑，也可以手动运行）：它用 Secret 签一个临时文件并用 `upgrade.PUBLIC_KEY` 验，绿了才说明打 tag 后能发布。
4. 再 `git tag vX.Y.Z && git push origin vX.Y.Z`，等 `release` workflow 通过。自 0.2.51 起，`release` 先调用 `test.yml`，在 tag 指向的提交上重跑完整测试；`source` 通过 `needs: tests` 等测试成功后才发布。第 3 步仍要做：先确认主分支测试通过，再打 tag。
   `source` 任务会用仓库 Secret `SERVER_RELEASE_SIGNING_KEY`（服务端发布密钥，2026-12-06 用户定为放 GitHub、CI 自动签）给源码包签名，附上 `.sig`。没有这个 Secret 或签名对不上 `vps2vpn/upgrade.py` 的 `PUBLIC_KEY`，什么都不发布。面板升级只装带正确 `.sig` 的版本。密钥用 `tools/new_release_key.sh` 生成，只生成一次：换密钥后，装着旧公钥的服务器没法在面板里升级到新密钥签的版本，要在那台上运行一次安装命令。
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
