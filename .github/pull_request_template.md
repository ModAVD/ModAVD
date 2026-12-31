<!--
中文或英文都可以。PR 怎么审、怎么合：https://modavd.github.io/develop/#review-and-merge
Write in Chinese or English. How pull requests are reviewed and merged: https://modavd.github.io/en/develop/#review-and-merge
-->

## 改了什么 / What changed

<!--
先说用户遇到了什么、现在有什么变化。别用文件名、函数名或提交流程开头。
Start with what people experienced and what happens now. Skip lists of files, functions or PR steps.
-->

## 需要注意的地方 / Things to note

<!--
有兼容性或数据风险再写影响和恢复办法。跨仓时附配套 PR 和合并、发布顺序。无关可删。
Mention compatibility or data risks and recovery if relevant. Link companion PRs and give merge and release order. Otherwise omit.
-->

## 怎么验证的 / How it was verified

<!--
先写实际结果和没测的部分，命令和脱敏证据可折叠。只改文档、CI 或测试时，写对应检查结果即可，无需启动实例。
若需上机，写明场景和结果。可摘录「问题反馈 → 复制配置信息」或 tools\modavd.exe report-config 的脱敏输出，补齐缺少的版本和实例设置。
Give results and gaps first. Collapse commands and redacted evidence. Docs, CI or tests only? Report the relevant checks. No instance needed.
For instance tests, describe the scenario and result. Use redacted excerpts from Problem reports → Copy configuration info or tools\modavd.exe report-config and add missing versions and instance settings.
-->

<details>
<summary>截图或详细验证记录（没有可删除） / Screenshots or test details (optional)</summary>

<!-- 粘贴脱敏记录，保留空行。 / Paste redacted evidence between blank lines. -->

</details>

## AI 使用情况 / AI assistance

<!--
没用 AI 可删。规划、执行、审查分行写，换模型或强度另起一行。只填实际做过的事。档位与示例见 https://modavd.github.io/develop/ai#ai-pr
只显示开关就写开或关。看不到的项写「未显示」，确认由工具自动选择且隐藏时写「自动（未显示）」。不要猜。
Omit if unused. Separate planning, execution and review. Start a new row when the model or effort changes. See https://modavd.github.io/en/develop/ai#ai-pr
For a toggle, write on or off. Use “not shown” for hidden fields and “auto (undisclosed)” only for known automatic selection. Do not guess.
-->

| 任务 / Task | 模型名称和版本 / Model and version | 实际推理强度 / Actual reasoning effort |
|---|---|---|
|  |  |  |

## 核对 / Checklist

<!-- 不适用的项可删。 / Delete items that do not apply. -->

- [ ] 已写明检查结果和没测的部分。界面、启动、输入、截图等实例上能看出来的改动，已在实例测过 / Reported results and gaps. Tested changes to UI, startup, input, capture or other visible behavior on a real instance
- [ ] 用户可见改动已附 `changelog.d/<名字>.<feat|fix|change|remove>.md`，正好两行（第一行中文，第二行英文，中间不空行） / User-visible changes include `changelog.d/<name>.<feat|fix|change|remove>.md` with exactly two lines (Chinese first, then English, no blank line between)
- [ ] 已同步中英文文档，或已说明需要协助翻译 / Updated paired documents or asked for translation help
- [ ] 仅跨仓改动需要，已关联配套 PR 并说明合并和发布顺序 / Cross-repository changes only: linked companion PRs and described merge and release order

<!--
对应的 issue 写在下面这一行；没有就删掉。不写 Fixes / Closes：issue 在发版时关。
Name the issue on the line below, or delete the line if there is none. Do not write Fixes / Closes: issues are closed at release time.
-->
Refs ModAVD/ModAVD#
