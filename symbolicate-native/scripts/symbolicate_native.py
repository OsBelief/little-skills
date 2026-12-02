#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
symbolicate_native.py — 从 Android logcat tombstone 提取 native 崩溃堆栈,
用 addr2line + 带符号表 .so 解析成「函数 + 文件:行」,把符号化报告写成 txt
放到 .so 同目录。

用法:
    symbolicate_native.py <log_file> <symbols_so> [--addr2line PATH] [-o OUTPUT] [-q]
"""

import argparse
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

# ---------------------------------------------------------------------------
# ABI 检测
# ---------------------------------------------------------------------------

ELF_MAGIC = b"\x7fELF"
EM_ARM = 0x28
EM_AARCH64 = 0xB7

# ABI -> (addr2line 工具名, 显示名)
ABI_TOOLS: Dict[str, Tuple[str, str]] = {
    "arm": ("arm-linux-androideabi-addr2line", "armeabi-v7a"),
    "arm64": ("aarch64-linux-android-addr2line", "arm64-v8a"),
}

# fallback:用户 ~/.zshrc 里配的 NDK21 LLVM 工具链
NDK21_FALLBACK = Path.home() / "Library/Android/sdk/ndk/21.0.6113669/toolchains/llvm/prebuilt/darwin-x86_64/bin"


def detect_abi(so_path: Path) -> str:
    """读 ELF header 判断 ABI,返回 'arm' / 'arm64'。"""
    try:
        with open(so_path, "rb") as f:
            head = f.read(20)
    except OSError as e:
        sys.exit(f"[错误] 无法读取 .so 文件 {so_path}: {e}")
    if len(head) < 20 or head[:4] != ELF_MAGIC:
        sys.exit(f"[错误] {so_path} 不是 ELF 文件(无法检测 ABI)")
    e_machine = struct.unpack_from("<H", head, 0x12)[0]
    if e_machine == EM_ARM:
        return "arm"
    if e_machine == EM_AARCH64:
        return "arm64"
    sys.exit(f"[错误] 不支持的 ELF e_machine=0x{e_machine:x}(仅支持 ARM / arm64)")


def find_addr2line(abi: str, override: Optional[str]) -> str:
    """优先级:--addr2line 显式 > PATH(shutil.which)> NDK21 fallback。"""
    tool = ABI_TOOLS[abi][0]
    if override:
        if not Path(override).exists():
            sys.exit(f"[错误] 指定的 addr2line 不存在: {override}")
        return override
    in_path = shutil.which(tool)
    if in_path:
        return in_path
    fb = NDK21_FALLBACK / tool
    if fb.exists():
        return str(fb)
    sys.exit(f"[错误] 找不到 {tool},请用 --addr2line 指定,或把它所在目录加入 PATH")


# ---------------------------------------------------------------------------
# logcat 行解析
# ---------------------------------------------------------------------------

# 标准 threadtime 格式: MM-DD HH:MM:SS.ms  pid tid level tag : msg
LOGCAT_RE = re.compile(
    r"^(?P<date>\d{2}-\d{2})\s+(?P<time>\d{2}:\d{2}:\d{2}\.\d+)\s+"
    r"(?P<pid>\d+)\s+(?P<tid>\d+)\s+(?P<level>[VDIWEF])\s+"
    r"(?P<tag>.*?)\s*:\s(?P<msg>.*)$"
)

# 栈帧: #00 pc 0102c11c  /data/app/.../libfoo.so   (offset 容忍带/不带 0x;module 可为路径/[stack]/<unknown>)
FRAME_RE = re.compile(
    r"^\s*#(?P<frame>\d{1,3})\s+pc\s+(?P<offset>0x[0-9a-fA-F]+|[0-9a-fA-F]{6,16})\s+"
    r"(?P<module>\S+)(?:\s+\((?P<sym>[^)]*)\))?\s*$"
)

# tombstone 头部字段
RE_TOMBSTONE_START = re.compile(r"^\*\*\* \*\*\* \*\*\*")
RE_FINGERPRINT = re.compile(r"^Build fingerprint: '(.+)'$")
RE_ABI = re.compile(r"^ABI: '(.+)'$")
RE_PID = re.compile(r"^pid: (\d+), tid: (\d+), name: (.+?)\s*>>>\s*(\S+)\s*<<<")
RE_SIGNAL = re.compile(
    r"^signal (\d+) \((\w+)\)(?:, code \d+ \((\w+)\))?(?:, fault addr (0x[0-9a-fA-F]+))?"
)
RE_ABORT = re.compile(r"^abort message:?\s*'?(.*?)'?$")

# 寄存器行: 整行是 name hexvalue 对(ARM32 / arm64 同构)
RE_REG_LINE = re.compile(
    r"^(?:[a-z0-9]+\s+[0-9a-fA-F]{2,16})(?:\s+[a-z0-9]+\s+[0-9a-fA-F]{2,16})*$"
)
RE_REG_PAIR = re.compile(r"([a-z0-9]+)\s+([0-9a-fA-F]{2,16})")


@dataclass
class Frame:
    frame_no: int
    offset: int
    module: str
    sym: Optional[str] = None

    @property
    def module_basename(self) -> str:
        return os.path.basename(self.module.rstrip("/")) if self.module else self.module


@dataclass
class Tombstone:
    fingerprint: Optional[str] = None
    abi: Optional[str] = None
    pid: Optional[int] = None
    tid: Optional[int] = None
    thread_name: Optional[str] = None
    process: Optional[str] = None
    signal_num: Optional[int] = None
    signal_name: Optional[str] = None
    code_name: Optional[str] = None
    fault_addr: Optional[int] = None
    abort_message: Optional[str] = None
    frames: List[Frame] = field(default_factory=list)
    registers: Dict[str, int] = field(default_factory=dict)


def strip_logcat_prefix(line: str) -> Optional[Tuple[str, str, str]]:
    """返回 (level, tag, msg) 或 None(非标准 threadtime 行)。"""
    m = LOGCAT_RE.match(line.rstrip("\n"))
    if not m:
        return None
    return m.group("level"), m.group("tag").strip(), m.group("msg")


def parse_frame(msg: str) -> Optional[Frame]:
    m = FRAME_RE.match(msg)
    if not m:
        return None
    return Frame(
        frame_no=int(m.group("frame")),
        offset=int(m.group("offset"), 16),
        module=m.group("module"),
        sym=m.group("sym"),
    )


def parse_register_line(msg: str) -> Dict[str, int]:
    s = msg.strip()
    if not s or not RE_REG_LINE.match(s):
        return {}
    return {name: int(val, 16) for name, val in RE_REG_PAIR.findall(s)}


def _fill_tombstone(ts: Tombstone, msg: str) -> None:
    """把一行 F DEBUG 消息归入 tombstone 的对应字段。"""
    m = RE_FINGERPRINT.match(msg)
    if m:
        ts.fingerprint = m.group(1)
        return
    if RE_ABI.match(msg):
        ts.abi = RE_ABI.match(msg).group(1)
        return
    m = RE_PID.match(msg)
    if m:
        ts.pid = int(m.group(1))
        ts.tid = int(m.group(2))
        ts.thread_name = m.group(3).strip()
        ts.process = m.group(4)
        return
    m = RE_SIGNAL.match(msg)
    if m:
        ts.signal_num = int(m.group(1))
        ts.signal_name = m.group(2)
        ts.code_name = m.group(3)
        if m.group(4):
            ts.fault_addr = int(m.group(4), 16)
        return
    m = RE_ABORT.match(msg)
    if m:
        text = m.group(1).strip()
        ts.abort_message = (ts.abort_message + " " + text) if ts.abort_message else text
        return
    frame = parse_frame(msg)
    if frame:
        ts.frames.append(frame)
        return
    regs = parse_register_line(msg)
    if regs:
        ts.registers.update(regs)
        return
    # 其余行(backtrace: / Revision: / 空行等)忽略


def iter_tombstones(log_path: Path) -> Iterator[Tombstone]:
    """按行状态机切分 tombstone 段。只认 F DEBUG 行,天然过滤其它 pid 插入。"""
    current: Optional[Tombstone] = None
    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parsed = strip_logcat_prefix(line)
            if parsed is None:
                continue
            level, tag, msg = parsed
            if not (level == "F" and tag == "DEBUG"):
                continue
            if RE_TOMBSTONE_START.match(msg):
                if current is not None:
                    yield current
                current = Tombstone()
                continue
            if current is None:
                continue
            _fill_tombstone(current, msg)
    if current is not None:
        yield current


# ---------------------------------------------------------------------------
# 符号化
# ---------------------------------------------------------------------------

def compute_load_base(ts: Tombstone, target_so: str) -> Optional[int]:
    """反推目标 so 的加载基址。

    仅当崩溃帧(frame #00)属于目标 so 时可靠:此时寄存器 pc 的绝对地址
    对应 frame#00 的库内偏移,base = pc − offset(对 SIGILL/SIGSEGV 都成立)。
    退而求其次用 fault_addr(仅对执行类故障 == pc)。
    """
    if not ts.frames:
        return None
    frame0 = ts.frames[0]
    if frame0.module_basename != target_so:
        return None
    if "pc" in ts.registers:
        base = ts.registers["pc"] - frame0.offset
        return base if base >= 0 else None
    if ts.fault_addr is not None:
        base = ts.fault_addr - frame0.offset
        return base if base >= 0 else None
    return None


def symbolicate(addr2line: str, so_path: Path, offsets: List[int]) -> Dict[int, Tuple[str, str]]:
    """批量调用 addr2line(只加载一次 .so)。返回 {offset: (func, file_line)}。"""
    if not offsets:
        return {}
    args = [addr2line, "-C", "-f", "-e", str(so_path)] + [hex(o) for o in offsets]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, check=True)
    except FileNotFoundError:
        sys.exit(f"[错误] addr2line 不可执行: {addr2line}")
    except subprocess.CalledProcessError as e:
        sys.exit(f"[错误] addr2line 调用失败: {e.stderr.strip()}")
    lines = proc.stdout.splitlines()
    result: Dict[int, Tuple[str, str]] = {}
    for i, off in enumerate(offsets):
        func = lines[2 * i] if 2 * i < len(lines) else "??"
        fileline = lines[2 * i + 1] if 2 * i + 1 < len(lines) else "??:0"
        result[off] = (func, fileline)
    return result


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------

def format_report(
    meta: Dict[str, str],
    tombstones: List[Tuple[Tombstone, Optional[int]]],
    sym: Dict[int, Tuple[str, str]],
    target_so: str,
) -> str:
    lines: List[str] = []
    bar = "=" * 64
    lines.append(bar)
    lines.append("Native 崩溃符号化报告")
    lines.append(f"日志文件   : {meta['log']}")
    lines.append(f"符号库     : {meta['so']}")
    lines.append(f"ABI        : {meta['abi_display']} ({meta['abi_tool']})")
    lines.append(f"addr2line  : {meta['addr2line']}")
    lines.append(f"生成时间   : {meta['timestamp']}")
    lines.append(f"说明       : 标记 [无符号库] 的栈帧未提供对应符号库;?? 表示该地址无符号(通常是 .so 版本不匹配)")
    lines.append(bar)

    for idx, (ts, lb) in enumerate(tombstones, 1):
        lines.append("")
        lines.append(f"{'=' * 20} Crash #{idx} {'=' * 20}")

        sigline = f"signal  : {ts.signal_name or '?'}"
        if ts.signal_num is not None:
            sigline += f"  (signal {ts.signal_num})"
        if ts.code_name:
            sigline += f", code {ts.code_name}"
        lines.append(sigline)
        if ts.fault_addr is not None:
            lines.append(f"fault addr: 0x{ts.fault_addr:x}")
        pidstr = f"pid {ts.pid}" if ts.pid is not None else "pid ?"
        lines.append(f"process : {ts.process or '?'}  ({pidstr})")
        tidstr = f"tid {ts.tid}" if ts.tid is not None else "tid ?"
        lines.append(f"thread  : {ts.thread_name or '?'}  ({tidstr})")
        if ts.abi:
            lines.append(f"ABI     : {ts.abi}")
        if ts.fingerprint:
            lines.append(f"build   : {ts.fingerprint}")
        if lb is not None:
            lines.append(f"load base: 0x{lb:x}  (由 pc 寄存器 − frame#00 offset 反推)")

        # backtrace
        lines.append("")
        lines.append("--- backtrace ---")
        if not ts.frames:
            lines.append("  (无栈帧)")
        for fr in ts.frames:
            mod_b = fr.module_basename
            if mod_b == target_so:
                func, fl = sym.get(fr.offset, ("??", "??:0"))
                lines.append(f"  #{fr.frame_no:02d}  pc 0x{fr.offset:08x}  {mod_b}")
                lines.append(f"        → {func}")
                lines.append(f"          {fl}")
            else:
                lines.append(f"  #{fr.frame_no:02d}  pc 0x{fr.offset:08x}  {fr.module}  [无符号库]")

        # 寄存器
        lines.append("")
        lines.append("--- 寄存器 ---")
        if not ts.registers:
            lines.append("  (无寄存器信息)")
        for name, val in ts.registers.items():
            cell = f"  {name:<5} 0x{val:08x}"
            if lb is not None and name in ("pc", "lr"):
                o = val - lb
                if o >= 0:
                    func, fl = sym.get(o, ("??", "??:0"))
                    cell += f"  → 0x{o:08x}  → {func}  {fl}"
            lines.append(cell)

        if ts.abort_message:
            lines.append("")
            lines.append(f"abort message: {ts.abort_message}")

    lines.append("")
    lines.append(bar)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="从 Android logcat 提取 native 崩溃堆栈,用 addr2line + 符号 .so 解析。"
    )
    parser.add_argument("log_file", help="logcat 日志文件路径")
    parser.add_argument("symbols_so", help="带符号表的 .so 文件路径(not stripped)")
    parser.add_argument("--addr2line", help="手动指定 addr2line 路径(默认按 ABI 自动查找)")
    parser.add_argument("-o", "--output", help="输出 txt 路径(默认 .so 同目录)")
    parser.add_argument("-q", "--quiet", action="store_true", help="少打印日志")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="[%(levelname)s] %(message)s",
    )

    log_path = Path(args.log_file).expanduser().resolve()
    so_path = Path(args.symbols_so).expanduser().resolve()
    if not log_path.is_file():
        sys.exit(f"[错误] 日志文件不存在: {log_path}")
    if not so_path.is_file():
        sys.exit(f"[错误] .so 文件不存在: {so_path}")

    abi = detect_abi(so_path)
    abi_tool, abi_display = ABI_TOOLS[abi]
    addr2line = find_addr2line(abi, args.addr2line)
    target_so = so_path.name
    logging.info("ABI=%s 目标 so=%s addr2line=%s", abi_display, target_so, addr2line)

    tombstones = list(iter_tombstones(log_path))
    if not tombstones:
        sys.exit("[提示] 日志中未发现 native 崩溃 tombstone(没有 F DEBUG / *** *** *** 段)")

    # 收集所有 offset 去重,一次性符号化(几百 MB 的 .so 只加载一次)
    all_offsets: set = set()
    per_ts: List[Tuple[Tombstone, Optional[int]]] = []
    for ts in tombstones:
        lb = compute_load_base(ts, target_so)
        per_ts.append((ts, lb))
        for fr in ts.frames:
            if fr.module_basename == target_so:
                all_offsets.add(fr.offset)
        if lb is not None:
            for rn in ("pc", "lr"):
                if rn in ts.registers:
                    o = ts.registers[rn] - lb
                    if o >= 0:
                        all_offsets.add(o)

    sym = symbolicate(addr2line, so_path, sorted(all_offsets))

    meta = {
        "log": str(log_path),
        "so": str(so_path),
        "abi_display": abi_display,
        "abi_tool": abi_tool,
        "addr2line": addr2line,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    report = format_report(meta, per_ts, sym, target_so)

    if args.output:
        out_path = Path(args.output).expanduser()
    else:
        out_path = so_path.parent / f"{so_path.stem}_{log_path.stem}_symbolicated.txt"
    out_path.write_text(report + "\n", encoding="utf-8")

    print(report)
    print(f"\n[完成] 共解析 {len(tombstones)} 个崩溃;报告已保存:{out_path}")


if __name__ == "__main__":
    main()
