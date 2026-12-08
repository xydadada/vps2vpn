# 当前状态（服务端）

最后更新：2026-12-08（最后核对的 commit：main `73f3611`）。当前状态、待办和发版步骤只写在这里；规矩在 `AGENTS.md`，目标在 `docs/goals.md`，做完的事和旧记录在 `HISTORY.md`。客户端的对应文件是 `xydadada/vps2vpn-client` 的 `STATUS.md`。

**接手第一步**：先 `git log origin/main` 和 `git ls-remote --heads origin`，和本页写的 commit 对一遍，再看一眼开着的 issue 和 PR。对不上就说明本页过期了，先按仓库实际情况改本页，再干活。

## 1. 当前状态（2026-12-08）

本节只写事实和指针；**待办全部在 GitHub issue 里**（第 3 节），这里不再抄一遍。

- **Latest：v0.2.59**（2026-12-08 00:18 UTC 发布，tag `f900b91`，带 `.sig`）：一键升级全部服务器和升级后自动回退（#458）、一行命令加服务器（#461）、一步搬主服务器（#462）、可选的 Lightsail 防火墙自动放行（#463）、走代理的网站不用 QUIC（#426 第 8 项）、Telegram 一键配对。main 在它之后还合了：#471（面板 5 秒实时流量、在线 Top 5、界面打磨）、#474（回退时连被换掉的核心程序一起放回）、#475（CI 抗网络抖动）、#472（会员自己设分流，#468）。这些进下一版。一键加服务器和搬主服务器要两台机器，还没在真服务器上跑过。
- **main 的 CI**：绿。12-06 之后 main 上的 `unit` 没再失败过（#404 里的几个计时测试已由 #392、#409 修好）；12-07 两次 `install-distros` 失败是发行版源超时，#475 已加重试。
- **用户的正式服务器**（一主多子共 9 台，2026-12-05 从旧面板原地换成 vps2vpn，有真实用户）：12-07 经用户打字同意全部升到 **0.2.58 发布版**，私有补丁已去掉（12-08 只读核对：9 台 app 目录和 v0.2.58 发布包逐文件 sha256 一致，体检全部 All good）。`legend-compat.json` 还在，0.2.58 的发布代码本身就读它。主服务器 Let's Encrypt IP 证书到 12-13 03:36 UTC；设置 `acme_proxy=auto`：直连 Let's Encrypt 不通时改走本机 WARP（#416），12-08 只测目录请求时这条路线通。剩 72 小时（12-10 03:36 UTC）起自动续，**第一次自动续期结果要在 12-10 之后确认**（#403）。用户电脑每天 09:00（北京时间）跑只读体检。正式服务器的升级、改配置仍要用户打字同意；地址和细节只在用户电脑 `C:\actions-runner\shared\`，不进仓库。
- **测试服务器**（地址只在用户电脑上）：12-08 从 0.2.58 用 `vps2vpn upgrade` 升到 0.2.59，约 30 秒，没回退，体检 24/24（升级前备份 `vps2vpn-20261208-001842.json`）。测试工具在用户电脑 `C:\actions-runner\vps2vpn-lab\upgrade-e2e\`。改动前先 `sudo vps2vpn backup`。
- **开着的 PR**：没有（现查 GitHub）。
- 当前方向：服务端「傻瓜式」做到极致（12-04）；迁移收尾和正式服务器回到发布版（12-05、12-06）。两个 AI 同时在干活，怎么协作见 `AGENTS.md`「多个 AI 同时工作」。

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

## 3. 待办

全部在 GitHub issue 里，开工前在 issue 上认领（规则见 `AGENTS.md`），总索引 #424。2026-12-08 的优先顺序：

1. **P0**：#403 正式服务器看护（主服务器证书 12-10 起第一次经 WARP 自动续期，要确认续上；Telegram 告警要用户自己配对）；#425、#402 收尾（正式服务器已是 0.2.58 发布版，剩验收项）。
2. **P1**：#405 云端发版 workflow（现在发版仍经用户电脑）；#406 两个 AI 协作的剩余项；#407 迁移收尾（IPv6 线路默认值、中转入口）。
3. 以前的待办（2026-11-27 离线审查包的分拣清单、入口服务器和每台设备单独凭据的选项）已移到 `HISTORY.md` 第 4 节。还有效的条目要先开成 issue 再做。
