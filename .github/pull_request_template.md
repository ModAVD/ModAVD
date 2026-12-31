<!--
中文或英文都可以。PR 怎么审、怎么合：https://modavd.github.io/develop/#review-and-merge
Write in Chinese or English. How pull requests are reviewed and merged: https://modavd.github.io/en/develop/#review-and-merge
-->

## 改了什么 / What changed

<!--
原来什么情况下会出问题？现在有什么变化？小改动一两句话就够了。引擎或窗口补丁请注明基于哪个仓库、分支和提交。
What used to happen, and what changes now? A sentence or two is enough for a small fix. For engine or window patches, give the source repository, branch and base commit.
-->

## 需要注意的地方 / Things to note

<!--
没有就删除本节。只写相关的平台、硬件、引擎或实例。可能影响已有数据或默认设置时，说明风险和恢复办法。
跨仓改动附配套 PR，写明合并顺序、能否搭配旧版、是否需要一起发版。
Omit this section if it does not apply. Mention affected platforms, hardware, engines or instances. If existing data or defaults are at risk, explain how to recover.
Link companion PRs and state the merge order, compatibility with older versions and whether the changes must ship together.
-->

## 怎么验证的 / How it was verified

<!--
先写实际结果和没测的部分，再附命令。用过 AI 的，说明它实际跑了什么。
改动会在实例上表现出来的，必须上机测。写明系统版本、CPU、显卡、ModAVD 和引擎版本、实例配置、场景和结果，附脱敏日志或截图。发版回归不会专门测你的改动，没写清楚的 PR 不合。
性能优化请在相同条件下交替测几轮。涉及数据盘、升级或开关机时，说明正常操作和中断后恢复的测试结果。
Start with the results and gaps, then give the commands. Say what any AI tools actually ran.
Changes visible on an instance require a real instance test. Give the OS version, CPU, GPU, ModAVD and engine versions, instance settings, scenarios and results, with redacted logs or screenshots. Release regression tests do not cover your change specifically. We need this evidence to merge.
For performance changes, alternate between builds over several runs under the same conditions. For disks, upgrades, startup or shutdown, report both normal operation and recovery after interruption.
-->

<details>
<summary>截图或详细验证记录（没有可删除） / Screenshots or test details (optional)</summary>

<!-- 贴脱敏后的记录，上下留空行。 / Paste redacted evidence between blank lines. -->

</details>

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

- [ ] 已写明实际检查、命令、结果和没测的部分。会在实例上表现出来的改动已上机验证 / Listed checks, commands, results and gaps, including real instance tests where required
- [ ] 用户可见的改动带了 `changelog.d/<名字>.<feat|fix|change|remove>.md`，先中文再英文。仅开发、测试、CI 或文档改动免填 / For user-visible changes, added `changelog.d/<name>.<feat|fix|change|remove>.md` with Chinese first and English second. Skip for development, tests, CI or docs only
- [ ] 中英成对的文档都改了，或已说明需要协助翻译 / Updated both languages of paired documents or asked for translation help
- [ ] 跨仓改动已关联配套 PR，说明合并和发布顺序 / Linked companion PRs and specified merge and release order for changes across repositories

<!--
对应的 issue 写在下面这一行；没有就删掉。不写 Fixes / Closes：issue 在发版时关。
Name the issue on the line below, or delete the line if there is none. Do not write Fixes / Closes: issues are closed at release time.
-->
Refs ModAVD/ModAVD#
