# 待收录的补丁 / Patches waiting to be taken in

已经合并、还没收进 `patches/` 的引擎和窗口补丁放在这里。收录后从这里删掉，署名保留。怎么改源码、导出补丁见文档站[模拟器本体](https://modavd.github.io/develop/emulator)。

- 每个主题一个目录：`incoming/<主题>/*.patch`。目录名用小写字母、数字、`.`、`_`、`-`，只对某个平台有效的带上平台名。
- 补丁是 `git format-patch` 的原样输出，不含 `Co-authored-by`。作者邮箱用 GitHub 的 noreply 地址。
- 测试脚本放 `incoming/<主题>/tests/`，不放进补丁。
- `python scripts/checks.py metadata` 检查目录名、补丁格式和作者邮箱，CI 也会跑。
- Windows 的补丁随下一版发出。Linux、macOS 的留在这里，等对应平台出整包时收录。

等平台出包的主题：

| 主题 | 内容 | 在等什么 |
|---|---|---|
| [`linux-next-fishtank`](linux-next-fishtank/) | Linux 上的独立窗口（[#767](https://github.com/ModAVD/ModAVD/pull/767)） | Linux 整包（[#27](https://github.com/ModAVD/ModAVD/issues/27)） |

---

Engine and window patches that are merged but not yet taken into `patches/` are kept here. They are removed from here once taken in, with their authorship kept. How to change the source and export a patch is in [The emulator itself](https://modavd.github.io/en/develop/emulator) on the docs site.

- One directory per topic: `incoming/<topic>/*.patch`. Directory names use lowercase letters, digits, `.`, `_` and `-`. A topic that only applies to one platform names that platform.
- A patch is the unchanged output of `git format-patch`, without `Co-authored-by`. The author e-mail is a GitHub noreply address.
- Test scripts go in `incoming/<topic>/tests/`, not in the patch.
- `python scripts/checks.py metadata` checks directory names, the patch format and author e-mails, and CI runs it too.
- Windows patches ship with the next release. Linux and macOS patches stay here until that platform gets a package.

Topics waiting for a platform package:

| Topic | What it is | Waiting for |
|---|---|---|
| [`linux-next-fishtank`](linux-next-fishtank/) | The separate window on Linux ([#767](https://github.com/ModAVD/ModAVD/pull/767)) | A Linux package ([#27](https://github.com/ModAVD/ModAVD/issues/27)) |
