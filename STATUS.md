# 当前状态（服务端）

最后更新：2026-12-08（最后核对的 commit：main `dfd803b`）。当前状态、待办和发版步骤只写在这里；规矩在 `AGENTS.md`，目标在 `docs/goals.md`，做完的事和旧记录在 `HISTORY.md`。客户端的对应文件是 `xydadada/vps2vpn-client` 的 `STATUS.md`。

**接手第一步**：先 `git log origin/main` 和 `git ls-remote --heads origin`，和本页写的 commit 对一遍，再看一眼开着的 issue 和 PR。对不上就说明本页过期了，先按仓库实际情况改本页，再干活。

## 1. 当前状态（2026-12-08）

本节只写事实和指针；**待办全部在 GitHub issue 里**（第 3 节），这里不再抄一遍。

- **Latest：v0.2.58**（2026-12-07 05:20 UTC 发布）。**下一版 0.2.59** 的 PR 已备好（`VERSION`、`PINNED_TAG`、CHANGELOG、`docs/release-notes/v0.2.59.md`），含一键升级全部服务器和升级后自动回退（#458）、一行命令加服务器（#461）、一步搬主服务器（#462）、可选的 Lightsail 防火墙自动放行（#463）、走代理的网站不用 QUIC（#426 第 8 项）、Telegram 一键配对。用户 12-07 在对话里打字同意发版，经用户电脑打 tag。这些功能都还没在真服务器上跑过，发版后先在测试服务器实测。
- **main 的 CI**：偶发失败（靠真实计时的测试在并行跑时超时）见 #404；`test_upgrade_restart` 的修复已经单独合了（#409）。
- **用户的正式服务器**（一主多子，2026-12-05 从旧面板原地换成 vps2vpn，有真实用户）：跑的是 0.2.56 前的 main 加 4 个私有补丁，**不是发布版**。在面板、Telegram 或主面板里升级到 0.2.57 会去掉补丁、旧客户端会断，**不要升级**。要等 0.2.58 在测试服务器演练过、用户打字同意后，才把正式服务器换成发布版（见 #402 的验收清单）。主服务器的 Let's Encrypt IP 证书 12-06 经本机 WARP 手动续过一次，到 12-13 03:36 UTC；装上 0.2.58 之前自动续期仍会失败，12-12 前要再手动续一次（#403）。12-07 按用户同意改过自定义分流名单（备份在主服务器 /root/v2v-migrate/）。正式服务器的地址和细节只在用户电脑 `C:\actions-runner\shared\`，不进仓库。
- **测试服务器**（地址只在用户电脑上）：12-06 用本地模拟的版本验证过面板一键升级（正常升级 31–36 秒、坏版本自动回滚、签名不对被拒、只换面板时三个核心不重启）。测试工具在用户电脑 `C:\actions-runner\vps2vpn-lab\upgrade-e2e\`。0.2.57 发出后再用真实 GitHub 发布确认一次签名链路。改动前先 `sudo vps2vpn backup`。
- **开着的 PR**：#382（浏览器打开订阅链接自动跳到客户端，等用户打字说「合并」，别的 AI 不要合）、#389（dependabot），以及 0.2.59 发版 PR。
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

全部在 GitHub issue 里，开工前在 issue 上认领（规则见 `AGENTS.md`）。2026-12-06 的优先顺序：

1. **P0**：#402 正式服务器回到发布版（私有补丁做成通用功能，含各客户端兼容验收）；#403 正式服务器看护（**主服务器证书 12-10 到期，续期没确认过**）；#404 main 偶发失败。
2. **P1**：#405 云端发版并发 0.2.57（客户端对应 vps2vpn-client#369）；#406 两个 AI 协作（标签、自动合并、清理分支、共享文件夹）；#407 迁移收尾（分流对比、关键词和 IP 规则、倍率、IPv6）。
   正式服务器换成发布版的顺序：发 0.2.58 → 测试服务器演练（旧客户端、新订阅、隧道、续期）→ 用户打字同意 → 正式服务器逐台升级。
3. 以前的待办（2026-11-27 离线审查包的分拣清单、入口服务器和每台设备单独凭据的选项）已移到 `HISTORY.md` 第 4 节。还有效的条目要先开成 issue 再做。
