# 当前状态（服务端）

最后更新：2026-12-08（最后核对的 commit：main `e1ed6a6`）。当前状态、待办和发版步骤只写在这里；规矩在 `AGENTS.md`，目标在 `docs/goals.md`，做完的事和旧记录在 `HISTORY.md`。客户端的对应文件是 `xydadada/vps2vpn-client` 的 `STATUS.md`。

**接手第一步**：先 `git log origin/main` 和 `git ls-remote --heads origin`，和本页写的 commit 对一遍，再看一眼开着的 issue 和 PR。对不上就说明本页过期了，先按仓库实际情况改本页，再干活。

## 1. 当前状态（2026-12-08，项目收尾）

**2026-12-08 用户决定不再在这个项目上花时间**：只修真正的 bug 和安全问题，不做新功能和优化。优化类 issue 和别的 AI 开的未完成 PR 已按「不做」关闭（#479 未合并：Reality 开 TFO 与 #427 实测结论相反，在线改网卡 qdisc 没实测）。

- **最后一版：v0.2.61**（发版 PR 合并后打 tag；打 tag 要用户在对话里打字同意，经用户电脑发布）：面板界面打磨（#482：手机底栏 8 个标签放得下、图表刻度不被盖住、登录页波浪线退到文字后面、手机表单一列）；协议实验室 QUIC 重连（#481，只影响开发工具）。上一版 v0.2.60（tag `9095c0a`）：会员自己设分流（#468 / #472）、Hysteria 2 上传窗口和 Xray DNS 调优（#477）、回退时连被换掉的核心程序一起放回（#474）、面板 5 秒实时流量和在线 Top 5（#471）、`vps2vpn version`（#476）。
- **main 的 CI**：绿（`install-distros` 偶尔因 openSUSE 源超时失败，与代码无关，重跑即可）。
- **用户的正式服务器**（一主多子共 9 台，有真实用户）：12-08 13:16 UTC 经用户打字同意全部升到 **0.2.60 发布版**，无私有补丁；以后用主服务器面板「一键升级全部服务器」。主服务器证书 `acme_proxy=auto`（直连不通走本机 WARP），12-10 03:36 UTC 起第一次自动续期。用户电脑每天 09:00（北京时间）跑只读体检。正式服务器的升级、改配置仍要用户打字同意；地址和细节只在用户电脑 `C:\actions-runner\shared\`，不进仓库。
- **测试服务器**（地址只在用户电脑上）：12-08 已是 0.2.60；用 `vps2vpn upgrade` 升级；改动前先 `sudo vps2vpn backup`。
- **开着的 PR**：没有。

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

项目已收尾，没有排期的待办。开着的 issue 只留真正的 bug / 安全问题（总索引 #424）。新问题先开 issue；只修小而明确的 bug。以前的待办和旧记录在 `HISTORY.md`。
