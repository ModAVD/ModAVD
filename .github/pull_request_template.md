<!--
中文或英文都可以。PR 怎么审、怎么合：https://modavd.github.io/develop/#review-and-merge
Write in Chinese or English. How pull requests are reviewed and merged: https://modavd.github.io/en/develop/#review-and-merge
-->

## 改了什么 / What changed



## 怎么验证的 / How it was verified

<!--
实际跑过的命令和结果；没测的照实写。改动会在实例上表现出来的，再写上机测试：Windows 版本和显卡、基于哪个 ModAVD 版本、实例配置、测了哪些场景、结果，附日志或截图。发版回归不会专门测你的改动，这里没写清楚的 PR 不合。用了 AI 工具的，写它实际跑过什么。
The commands you actually ran and their results; say plainly what was not tested. If the change shows on an instance, also describe the test on a real instance: Windows version and GPU, the ModAVD version it is based on, the instance settings, the scenarios you tested and the results, with logs or screenshots. The pre-release regression does not test your change specifically; a PR that does not make this clear is not merged. If an AI tool was used, say what it actually ran.
-->



## AI 使用情况 / AI assistance

<!--
用过 AI 就必须填。按任务逐行写实际模型和推理强度，规划、执行和审查分开写。只提供开关就写开或关，自动选择且查不到的项写「自动（未显示）」。没用 AI 可删掉本段。
最低推理强度和示例见 https://modavd.github.io/develop/ai#ai-pr
Required if you used AI. Use a row per task, including separate rows for planning, execution and review. For a toggle, write on or off. Mark hidden automatic choices as “auto (undisclosed)”. Remove this section if you used no AI.
Minimum effort and examples are at https://modavd.github.io/en/develop/ai#ai-pr
-->

| 任务 / Task | 模型名称和版本 / Model and version | 实际推理强度 / Actual reasoning effort |
|---|---|---|
|  |  |  |

## 核对 / Checklist

- [ ] 跑过的命令和结果写在上面；会在实例上表现出来的改动上机测过，场景和结果也写在上面 / The commands you ran and their results are above; a change that shows on an instance was tested on one, with the scenarios and results above
- [ ] 用户看得见的改动带了 `changelog.d/<名字>.<feat|fix|change|remove>.md`，两行：先中文、再英文（只动开发、测试、CI、文档的不用） / A change users can see comes with `changelog.d/<name>.<feat|fix|change|remove>.md`, two lines: Chinese, then English (not needed for development, tests, CI or docs)
- [ ] 中英成对的文档（`X.md`、`X.en.md`）两份都改了；只会一种语言的在上面说一声 / Both files of a Chinese / English pair (`X.md`, `X.en.md`) are changed; if you write only one of the languages, say so above

<!--
对应的 issue 写在下面这一行；没有就删掉。不写 Fixes / Closes：issue 在发版时关。
Name the issue on the line below, or delete the line if there is none. Do not write Fixes / Closes: issues are closed at release time.
-->
Refs ModAVD/ModAVD#
