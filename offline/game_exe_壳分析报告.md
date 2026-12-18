# game.exe 加壳情况分析报告

## 结论

**未发现加壳 / 保护壳。** `game.exe` 是一个正常的 32 位原生 Windows PE（PE32、x86、GUI），
表现与「易语言静态编译、未加壳」的客户端程序一致；不是 Armadillo、Themida、VMProtect、
UPX、ASPack 等已知壳或保护器。

> 若某个扫描器把它报成 `Armadillo v1.71`，那是对 MSVC 异常处理序言的通用特征误报，详见第 7 节。

## 1. 样本基本信息

| 项目 | 值 |
|---|---|
| 文件 | `game.exe` |
| 大小 | 4,317,184 字节（0x41E000） |
| SHA-256 | `e8d70078fce5acce2efc6622454fd52e53440c1c36d1121713e9cecbe33bec18` |
| MD5 | `e362690a4fa3d8ab8b71aa1175ffce33` |
| 格式 / 架构 | PE32，x86（Machine 0x014C），Windows GUI 子系统 |
| ImageBase / SizeOfImage | 0x00400000 / 0x00490000 |
| 入口点（EP） | RVA 0x0020E8EB，VA 0x0060E8EB，位于 `.text` |
| 链接器版本 | 6.0 |
| TimeDateStamp | 2026-11-12 07:31:08 UTC |
| 数字签名 | 无（Security 目录 RVA=0，Size=0） |
| 版本资源 | FileDescription=miniClient；ProductName=minimir；CompanyName=lw network；FileVersion/ProductVersion=3.1.0.1 |

## 2. 节区：名称、权限与熵都正常

| 节区 | RVA | 虚拟大小 | Raw 偏移 | Raw 大小 | 熵 | 权限 |
|---|---:|---:|---:|---:|---:|---|
| `.text` | 0x00001000 | 0x00248B6E | 0x00001000 | 0x00249000 | 6.463 | R-X（0x60000020） |
| `.rdata` | 0x0024A000 | 0x0019C4D8 | 0x0024A000 | 0x0019D000 | 6.782 | R--（0x40000040） |
| `.data` | 0x003E7000 | 0x0009B74A | 0x003E7000 | 0x0002A000 | 5.778 | RW-（0xC0000040） |
| `.rsrc` | 0x00483000 | 0x0000CB7C | 0x00411000 | 0x0000D000 | 6.047 | R--（0x40000040） |

判断依据：

- 四个节区使用链接器默认名，没有 `UPX0/UPX1`、`.vmp0/.vmp1`、`.adata`、`.themida` 之类壳节名。
- `.text` 的熵只有 6.46，且 4 KB 滑动窗口中 `.text` 范围内没有任何熵 > 7.0 的块；
  代码段没有被整体压缩或加密。
- `.data` 的虚拟大小远大于 Raw 大小（0x9B74A vs 0x2A000，Raw/虚拟 ≈ 0.27），
  这是未初始化数据区（BSS 类）被按内存对齐展开的正常现象，不是加壳特征。
- 没有同时可写又可执行的节区（无 RWX 节）。

## 3. 文件布局：无附加数据、无节区空洞

- 节区在内存中首尾相接：`.text` 结束 RVA 0x24A000 → `.rdata`，0x3E7000 → `.data`，0x483000 → `.rsrc`，
  `.rsrc` 对齐结束 0x490000 = `SizeOfImage`。
- 文件里同样首尾相接：0x1000 起 `.text` → 0x24A000 → 0x3E7000 → 0x411000 → 0x41E000。
- 最后一个节区 Raw 结束 = 0x41E000 = 文件大小，**overlay = 0**，尾部没有隐藏的压缩包/壳数据。
- 没有共享节、重叠节或异常巨大到可疑的节区。

## 4. 入口点就是正常的 MSVC 运行库启动代码

入口点开头字节：`55 8B EC 6A FF 68 28 8E 70 00 68 D4 1F 61 00 64 A1 ...`

反汇编前段：

```asm
0060E8EB  push ebp
0060E8EC  mov  ebp, esp
0060E8EE  push -1
0060E8F0  push 00708E28
0060E8F5  push 00611FD4
0060E8FA  mov  eax, dword ptr fs:[0]
0060E900  push eax
0060E901  mov  dword ptr fs:[0], esp
0060E908  sub  esp, 58h
0060E90B  push ebx
0060E90C  push esi
0060E90D  push edi
...
0060E911  call dword ptr [0064A320]   ; KERNEL32.GetVersion
...
0060E971  call dword ptr [0064A43C]   ; KERNEL32.GetCommandLineA
0060E99C  call dword ptr [0064A28C]   ; KERNEL32.GetStartupInfoA
0060E9BF  call dword ptr [0064A430]   ; KERNEL32.GetModuleHandleA
0060EA35  call dword ptr [0064A398]   ; KERNEL32.ExitProcess
```

这是典型的 MSVC CRT `mainCRTStartup` / `_tmainCRTStartup`：建立 SEH 帧、读版本、初始化堆和 I/O、
取命令行与启动信息，然后进入程序入口。不是压缩壳常见的「入口一跳 → 解压循环 → 改权限 → 跳到 OEP」结构。

## 5. 导入表与目录完整、不精简

- 静态导入 **16 个 DLL、共 551 个函数**：KERNEL32、USER32、GDI32、ADVAPI32、SHELL32、ole32、
  OLEAUT32、COMCTL32、WINMM、WS2_32、MSVFW32、AVIFIL32、MSIMG32、comdlg32、oledlg、WINSPOOL。
  （WININET 等由程序运行期再 `LoadLibrary` 加载。）
  函数名基本都是完整可读的 Win32 / MFC / 多媒体 / 网络 API，不存在加壳程序常见的「只导入
  LoadLibrary/GetProcAddress 少数几个函数」。
- 数据目录只存在 IMPORT(0x3E3770)、RESOURCE(0x483000)、IAT(0x24A000)，其余为空；
  无 TLS 回调表、无导出表、无 Load Config、无调试目录、无重定位表（未开 ASLR）。
- 导入表没有 `VirtualProtect`、`VirtualProtectEx`、`WriteProcessMemory`、`ReadProcessMemory`、
  `CreateRemoteThread`、`IsDebuggerPresent`、`NtQueryInformationProcess` 等壳/反调试常用 API。
  `VirtualAlloc`、`LoadLibraryA`、`GetProcAddress` 有导入，但它们是易语言运行库/插件加载的常规用途。

## 6. Rich 头与编译特征

- PE 头中的 Rich 头完整：在 0x80 处可解码出 `DanS` 标记（xor key = 0xF4DE9562），
  后面带有多组正常的编译工具链条目（prodid/build 组合包括 12/7291、11/8047、19/8022、10/9782 等），
  说明链接器元数据未被清除或重写。
- 在 `.rdata` 字符串中发现 `http://www.eyuyan.com`、`易语言...`（GBK）等文本，
  以及 `http://mir.uuuyx.com/mir/`、`/data/login.dll`、`\Skin.dll`、`\data\map.dll` 等客户端资源字符串。
  结合版本资源（miniClient / minimir / lw network），这是易语言编译的传奇类 minimir 客户端。
  易语言静态编译产物常带 MFC/VC6 运行库风格的标准入口和完整导入表，与上述观察吻合。

### 高熵数据不是壳

全文件按 4 KB 统计熵 > 7.0 的窗口共 140 个（573,440 字节），**全部落在 `.rdata`（0x252000–0x3B8000）**，
`.text` 内没有。逐个识别这些块的魔数，是大量内嵌的 JPEG（`FF D8 FF E0 ... JFIF`）、
GIF（`GIF89a`）、PNG（`89 50 4E 47`）等图片数据——高熵来自图片本身的压缩编码，
属于界面素材，不是可执行代码的加壳/加密块。

## 7. 关于 `Armadillo v1.71` 的误报

用 pypackerdetect（内置 PEiD 特征库）测试时，唯一命中的 `ep_only` 特征是：

```
[Armadillo v1.71]
signature = 55 8B EC 6A FF 68 ?? ?? ?? ?? 68 ?? ?? ?? ?? 64 A1
```

该特征恰好就是 **MSVC 编译器生成的异常处理函数序言**（`push ebp; mov ebp,esp; push -1;
push handler; ...; mov eax, fs:[0]`）。本样本入口前 16 字节为
`55 8B EC 6A FF 68 28 8E 70 00 68 D4 1F 61 00 64 A1`，只是撞了这个通用序言。
真正的 Armadillo 1.71 保护样本会在入口后进入自己的解密/重定位 stub，通常导入表很小、
代码段高熵且节区名异常；本样本在第 2–5 节的证据都与之相反。因此判定为**误报**。

## 8. 复核建议（动态）

若要动态确认：用 x32dbg 载入，断点停在入口点 0x60E8EB，单步执行可见它直接进入 CRT 初始化并调用
`GetVersion`、`GetCommandLineA`、`GetStartupInfoA` 等；在入口处对 `.text` 下内存访问断点/硬件断点，
若很快命中原始代码区且内存权限仍为只读可执行（RX），即可确认运行期也没有自定义解密壳。

## 范围说明

本结论只针对 `game.exe` 本体。它运行时加载的 `Skin.dll`、`abbe.dll` 以及 `data\` 下的
`login.dll`、`map.dll` 等插件 DLL 不在本次分析范围内，需要时单独送检。
