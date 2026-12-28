"""假 GitHub（只给 test-publish-prebuilt.ps1 用）：顶替 gh，按场景文件里的规则回答查询，不连网。

设了环境变量 MODAVD_PUBLISH_TEST_GH（指向这个文件）时，publish-prebuilt.ps1 把 gh 换成「python -I -B -X utf8 这个文件」。
场景：MODAVD_FAKE_GITHUB_SCENARIO 指的 JSON，规则列表，按顺序第一个匹配的生效：
  {"re": 正则（re.fullmatch 收到的参数用空格连起来）, "out": 标准输出, "file": 标准输出改成这个文件的原始字节,
   "err": 标准错误, "code": 退出码（默认 0）,
   "after": 正则；只在前面已经有一次调用匹配它以后才算（比如建完草稿才列得出来）,
   "rebuild": 在处理本次调用前给临时成品目录 changing 下的指定文件追加一个空格，模拟重编,
   "created": 为真时用上次建草稿命令的实际标题、说明和附件摘要覆盖 out 中的相应字段,
   "download": 模拟下载，把列表中的本地样本复制到命令指定的测试临时目录}
每次调用的参数追加一行 JSON 到 MODAVD_FAKE_GITHUB_LOG。没有规则匹配：标准错误报出来，退出码 99。
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

argv = sys.argv[1:]
with open(os.environ["MODAVD_FAKE_GITHUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(argv, ensure_ascii=False) + "\n")
with open(os.environ["MODAVD_FAKE_GITHUB_SCENARIO"], encoding="utf-8") as f:
    rules = json.load(f)
joined = " ".join(argv)
work = Path(os.environ["MODAVD_FAKE_GITHUB_SCENARIO"]).parent
with open(os.environ["MODAVD_FAKE_GITHUB_LOG"], encoding="utf-8") as log:
    before = [" ".join(json.loads(line)) for line in log][:-1]
for rule in rules:
    if rule.get("after") and not any(re.fullmatch(rule["after"], call, re.S) for call in before):
        continue
    if re.fullmatch(rule["re"], joined, re.S):
        # 只在单测的工作目录里模拟附件、草稿和扫描之后的重编。
        if rule.get("rebuild"):
            with (work / "artifacts" / "changing" / Path(rule["rebuild"]).name).open("ab") as f:
                f.write(b" ")
        if argv[:2] == ["release", "create"]:
            # 重编原件以后，按上传命令给的路径读三个附件，不能拿预先写好的摘要顶替。
            index = argv.index("--notes-file") + 1
            notes = Path(argv[index]).resolve()
            files = [Path(arg).resolve() for arg in argv[index + 1:]]
            assert notes.parent.parent == work.resolve() and notes.parent.name.startswith("publish-prebuilt-")
            assert len(files) == 3 and all(path.parent == notes.parent for path in files)
            assets = [{"name": p.name, "size": p.stat().st_size,
                       "digest": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()} for p in files]
            draft = {"name": argv[argv.index("--title") + 1], "body": notes.read_text(encoding="utf-8"), "assets": assets}
            (work / "draft.json").write_text(json.dumps(draft), encoding="utf-8")
        if rule.get("created"):
            release = json.loads(rule["out"])
            release.update(json.loads((work / "draft.json").read_text(encoding="utf-8")))
            rule["out"] = json.dumps(release)
        if rule.get("download"):
            dest = Path(argv[argv.index("--dir") + 1]).resolve()
            assert dest.parent == work.resolve()
            for path in rule["download"]:
                shutil.copyfile(path, dest / Path(path).name)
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
