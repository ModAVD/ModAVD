"""假 GitHub（只给 test-publish-prebuilt.ps1 用）：顶替 gh，按场景文件里的规则回答查询，不连网。

设了环境变量 MODAVD_PUBLISH_TEST_GH（指向这个文件）时，publish-prebuilt.ps1 把 gh 换成「python -I -B -X utf8 这个文件」。
场景：MODAVD_FAKE_GITHUB_SCENARIO 指的 JSON，规则列表，按顺序第一个匹配的生效：
  {"re": 正则（re.fullmatch 收到的参数用空格连起来）, "out": 标准输出, "file": 标准输出改成这个文件的原始字节,
   "err": 标准错误, "code": 退出码（默认 0）,
   "after": 正则；只在前面已经有一次调用匹配它以后才算（比如建完草稿才列得出来）}
每次调用的参数追加一行 JSON 到 MODAVD_FAKE_GITHUB_LOG。没有规则匹配：标准错误报出来，退出码 99。
"""
import json
import os
import re
import sys

argv = sys.argv[1:]
with open(os.environ["MODAVD_FAKE_GITHUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(argv, ensure_ascii=False) + "\n")
with open(os.environ["MODAVD_FAKE_GITHUB_SCENARIO"], encoding="utf-8") as f:
    rules = json.load(f)
joined = " ".join(argv)
with open(os.environ["MODAVD_FAKE_GITHUB_LOG"], encoding="utf-8") as log:
    before = [" ".join(json.loads(line)) for line in log][:-1]
for rule in rules:
    if rule.get("after") and not any(re.fullmatch(rule["after"], call, re.S) for call in before):
        continue
    if re.fullmatch(rule["re"], joined, re.S):
        if rule.get("file"):
            with open(rule["file"], "rb") as src:
                sys.stdout.buffer.write(src.read())
        elif rule.get("out") is not None:
            sys.stdout.write(rule["out"] + "\n")
        if rule.get("err"):
            sys.stderr.write(rule["err"] + "\n")
        sys.stdout.flush()
        sys.exit(int(rule.get("code", 0)))
sys.stderr.write("fake github: no rule for: " + joined + "\n")
sys.exit(99)
