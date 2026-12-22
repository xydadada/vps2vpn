# 当前状态（服务端）

最后更新：2026-12-22（最后核对的 commit：main `0d30168`，之后是 0.2.63 发版提交）。当前状态、待办和发版步骤只写在这里；规矩在 `AGENTS.md`，目标在 `docs/goals.md`，做完的事和旧记录在 `HISTORY.md`。客户端的对应文件是 `xydadada/vps2vpn-client` 的 `STATUS.md`。

**接手第一步**：先 `git log origin/main` 和 `git ls-remote --heads origin`，和本页写的 commit 对一遍，再看一眼开着的 issue 和 PR。对不上就说明本页过期了，先按仓库实际情况改本页，再干活。

## 1. 当前状态

2026-12-08 项目收尾，原有优化类 issue 已关闭。12-14 起另一个 AI（Codex）又提了 30 个 PR。12-22 审查后经 #549 全部合入 main（流量账期、加量与邀请额度、批量操作回执、网络超时、订阅分流、面板和会员中心），对应 issue #488–#557 已关闭。这批改动连同排版打磨（#559）和复制、导入按钮修复（#560）随 0.2.63 发布。

- **Latest 是 v0.2.63**（2026-12-22，提交见 tag），内容见 `docs/release-notes/v0.2.63.md`。上一版 v0.2.62（2026-12-09，`4377cf0`）包含内核反复崩溃告警和 journald 上限（#430 / #486）、面板首页 5 秒刷新只拉变化部分（#442 / #485）、命令行 `upgrade --all` 不再一开始就误判失败（#484）。
- **main 的 CI**：绿（`install-distros` 偶尔因 openSUSE 源超时失败，与代码无关，重跑即可）。
- **用户的正式服务器**（一主多子共 9 台，有真实用户）：12-09 经用户同意全部升到 **0.2.62 发布版**，无私有补丁，**还没升到 0.2.63**；用主服务器面板「一键升级全部服务器」。主服务器证书 `acme_proxy=auto`（直连不通走本机 WARP），12-10 03:36 UTC 起第一次自动续期。用户电脑每天 09:00（北京时间）跑只读体检。正式服务器的升级、改配置仍要用户打字同意；地址和细节只在用户电脑 `C:\actions-runner\shared\`，不进仓库。
- **测试服务器**（地址只在用户电脑上）：2026-12-15 用户自己关机了，连不上属正常。要用时先请用户开机，用 `vps2vpn upgrade` 升级，改动前先 `sudo vps2vpn backup`。

## 2. 怎么测试、怎么发版

离线测试（Windows 上要先指定 bash）：

```
PYTHONIOENCODING=utf-8 V2V_TEST_BASH="C:\Program Files\Git\usr\bin\bash.exe" python -m unittest discover -s tests -t . -v
```

发版步骤：
1. 改 `CHANGELOG.md`、`vps2vpn/__init__.py` 的 `VERSION`、`install.sh` 的 `PINNED_TAG`，以及 README 中英文两处测试数量。
2. 提交时只 add 自己改的文件。
3. 先 `git push origin main`，等 `test` workflow 全绿（容器里的安装和卸载只有 CI 能测）。再看 `release-key` workflow（改了 `upgrade.py`、`clientsync.py` 或发版 workflow 时推 main 自动跑，也可以手动运行）：它用 Secret 签一个临时文件并用 `upgrade.PUBLIC_KEY` 验，绿了才说明打 tag 后能发布。
4. 再 `git tag vX.Y.Z && git push origin vX.Y.Z`，等 `release` workflow 通过（`source` 发布后，`published` 任务会在全新机器上把上一个发布版用 `vps2vpn upgrade` 升到刚发布的文件；它失败说明发布出来的文件升不上去，要马上处理）。自 0.2.51 起，`release` 先调用 `test.yml`，在 tag 指向的提交上重跑完整测试；`source` 通过 `needs: tests` 等测试成功后才发布。第 3 步仍要做：先确认主分支测试通过，再打 tag。
   `source` 任务会用仓库 Secret `SERVER_RELEASE_SIGNING_KEY`（服务端发布密钥，2026-12-06 用户定为放 GitHub、CI 自动签）给源码包签名，附上 `.sig`。没有这个 Secret 或签名对不上 `vps2vpn/upgrade.py` 的 `PUBLIC_KEY`，什么都不发布。面板升级只装带正确 `.sig` 的版本。密钥用 `tools/new_release_key.sh` 生成，只生成一次：换密钥后，装着旧公钥的服务器没法在面板里升级到新密钥签的版本，要在那台上运行一次安装命令。
5. 用 `gh release edit vX.Y.Z --notes-file 说明.md` 写中英双语说明。
6. 用 `gh api repos/xydadada/vps2vpn/releases/latest` 确认它是 Latest。

客户端更新签名：Ed25519，签的是 `"vps2vpn-update-v1\n<文件名>\n<sha256>\n<大小>\n"` 这段文字，`.sig` 里是 64 字节签名的 base64。公钥写在客户端源码里。**私钥不进任何仓库，不经用户同意不轮换。**

## 3. 待办

待办见 GitHub issue（总索引 #424）。以前的待办和旧记录在 `HISTORY.md`。
