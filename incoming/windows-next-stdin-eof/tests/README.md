# 标准输入读到结尾的测试

`stdin_eof.py` 不开安卓、不开窗口，只用 `-machine none` 启动引擎的 QEMU，看它在各种标准输入下占不占 CPU、监视器还应不应答：

```powershell
python stdin_eof.py <引擎目录>\bin\qemu-system-x86_64.exe
```

要用引擎目录里原来的文件名，插件 `goldfish.dll` 只认这个名字。约一分钟跑完，全部通过才返回 0。
