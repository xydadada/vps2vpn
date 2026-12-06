# 参与贡献 / Contributing

谢谢你愿意帮忙。这个仓库是 vps2vpn 的服务端（面板、订阅、安装脚本、部署器），客户端在 [vps2vpn-client](https://github.com/xydadada/vps2vpn-client)。

## 先选对地方

- **怎么用、有什么想法**：到 [Discussions](https://github.com/xydadada/vps2vpn/discussions) 发帖。
- **bug**：[开 issue](https://github.com/xydadada/vps2vpn/issues/new/choose)，按模板填写版本和复现步骤。
- **安全问题**：不要公开发，按 [SECURITY.md](../SECURITY.md) 私下报告。

## 不要贴出隐私信息

仓库是公开的。issue、PR、日志、截图和测试里都不能出现真实的订阅链接、服务器 IP、域名、密钥、密码、邮箱或别人的账号。需要举例时用 `192.0.2.x`、`198.51.100.x`、`203.0.113.x`、`2001:db8::` 和 `example.com`。

## 提交代码

1. 先读 [AGENTS.md](../AGENTS.md)：仓库的规矩、测试方法和约定都写在那里。
2. 改动尽量小，一个 PR 只做一件事。用户能看到的文字按 [用词表](https://github.com/xydadada/vps2vpn/blob/main/docs/wording.md) 写。
3. 提交前跑测试和静态检查：`python tools/run_tests.py`（约 1 分钟），`pipx run ruff==0.16.9 check .`。
4. 提交信息用英文，格式照 Conventional Commits，比如 `fix(panel): keep the port when saving`。
5. 开 PR 时按模板写清楚改了什么、怎么验证的。

---

## English

Thanks for helping. This repository is the server (panel, subscriptions, install script, deployers); the client lives in [vps2vpn-client](https://github.com/xydadada/vps2vpn-client).

- **Questions and ideas**: [Discussions](https://github.com/xydadada/vps2vpn/discussions).
- **Bugs**: [open an issue](https://github.com/xydadada/vps2vpn/issues/new/choose) and fill in the template.
- **Security problems**: report them privately as described in [SECURITY.md](../SECURITY.md).

The repository is public. Never post real subscription links, server IPs, domains, keys, passwords, emails or other people's accounts. Use `192.0.2.x`, `198.51.100.x`, `203.0.113.x`, `2001:db8::` and `example.com` in examples.

Before sending code, read [AGENTS.md](../AGENTS.md), keep each pull request to one change, run `python tools/run_tests.py` and `pipx run ruff==0.16.9 check .`, and write commit messages in English using Conventional Commits.
