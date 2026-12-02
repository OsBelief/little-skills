---
name: symbolicate-native
description: 从 Android logcat 日志中提取 native 崩溃堆栈(tombstone),用 addr2line + 带符号表的 .so 解析成「函数 + 文件:行」。自动检测 ABI(armeabi-v7a/arm64-v8a)、自动找 addr2line、反推库加载基址解析寄存器 pc/lr,把符号化报告写成 txt 放到 .so 同目录。当用户提到「符号化 native 堆栈」「解析崩溃栈/调用栈」「addr2line」「这个 native crash 是什么原因」「符号表解析」,或提供 logcat tombstone 日志 + 带符号 .so 时使用。
---

# Native 崩溃堆栈符号化

从 Android logcat tombstone 提取 native 崩溃栈,用 addr2line + 带符号 .so 解析成「函数 + 文件:行」。一次跑通:自动检测 ABI、自动找 addr2line、批量解析(几百 MB 的 .so 只加载一次)、反推加载基址解析寄存器 pc/lr,报告写到 .so 同目录。

## 需要的输入

1. **logcat 日志文件**:含 `F DEBUG` tombstone 段(即 `*** *** *** ***` 开头的崩溃块)。通常是 `adb logcat -v threadtime` 抓的全量日志。
2. **带符号的 .so 文件**:必须 `not stripped`(带 `.debug_info`)。**版本必须与设备上崩溃的那个 .so 同一次构建**,否则栈帧解析出 `??`。可用 `file xxx.so` 确认是否 `not stripped`;不同构建的 `.text` 段地址布局会漂移,版本不匹配则全部 `??`。

## 处理流程

### 1. 确认输入

- 用户只给了日志没给 .so → 问用户要带符号 .so 路径;或提示从 CI / maven 取与崩溃版本匹配的**未 strip** 产物(如 tvbox native 的 `obj/local/<abi>/lib*.so`)。
- 用户不确定 .so 版本是否匹配 → 先跑一遍,看结果里 `??` 多不多;栈帧几乎全 `??` 就是版本不匹配,需换正确版本。

### 2. 运行脚本(必须用脚本,不要手动逐条敲 addr2line)

```bash
python3 /Users/colorful/Documents/xylink/skills/little-skills/symbolicate-native/scripts/symbolicate_native.py <log文件> <带符号.so>
```

可选参数:`--addr2line PATH`(手动指定 addr2line)、`-o OUTPUT`(自定义输出 txt 路径)、`-q`(静默)。

### 3. 转述结果

把脚本 stdout 里的关键信息转述给用户:
- 崩溃信号(SIGILL/SIGSEGV/SIGABRT...)、fault addr、崩溃线程名/进程。
- 符号化后的栈帧(`#NN pc <offset> → 函数 文件:行`)。
- **寄存器 pc/lr 的解析结果** —— 尤其 backtrace 被截断只剩 1 帧时,lr 是定位调用者的关键线索(脚本已用 pc 寄存器 − frame#00 offset 反推加载基址,自动解析 pc/lr)。
- 告知 txt 报告保存路径。

## 输出规范

- 报告 txt 默认保存到 **.so 同目录**,文件名 `<so名>_<日志名>_symbolicated.txt`。
- `[无符号库]`:该栈帧的 .so 未提供符号库(如 libc.so),无法解析,原样列出。
- `??`:该地址在 .so 里无符号信息,通常意味着 **.so 版本与崩溃版本不匹配**,需换匹配版本。

## 错误处理

- `日志中未发现 native 崩溃 tombstone`:日志里没有 `F DEBUG / *** *** ***` 段 → 让用户确认日志是否含崩溃、是否是 `adb logcat -v threadtime` 格式。
- `不是 ELF 文件 / 无法检测 ABI`:给的 .so 路径不对或不是有效 .so。
- `找不到 arm-linux-androideabi-addr2line`:addr2line 不在 PATH 且 NDK fallback 也不存在 → 用 `--addr2line` 显式指定,或把 NDK LLVM 工具链 bin 加入 PATH(参考 `~/Library/Android/sdk/ndk/21.0.6113669/toolchains/llvm/prebuilt/darwin-x86_64/bin`)。

## 注意事项

- 始终用中文与用户交互。
- tombstone 的 `#NN pc <offset>` 已是库内偏移,脚本直接喂 addr2line;寄存器里的 pc/lr 是绝对运行时地址,脚本用 `pc 寄存器 − frame#00 offset` 反推加载基址(base)后换算成库内偏移再解析(仅当崩溃帧 #00 属于目标 .so 时才可靠)。
- backtrace 在 logcat 里常被其它进程的日志打断,脚本只认 `F DEBUG` 行,已自动过滤插入行,无需手动处理。
- ABI 自动从 .so 的 ELF header 检测(ARM → `arm-linux-androideabi-addr2line`;arm64 → `aarch64-linux-android-addr2line`),无需用户指定。
- 处理大 .so(几百 MB)时首次调用 addr2line 较慢(加载调试信息),属正常。
