# CAXA-MCP: CAXA CAD 电子图板大模型自动化绘图服务

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/Protocol-MCP%20Standard-8A2BE2?style=for-the-badge" alt="MCP" />
  <img src="https://img.shields.io/badge/CAD-CAXA%202025%20%7C%202027-blue?style=for-the-badge" alt="CAXA" />
  <img src="https://img.shields.io/badge/Standard-GB%2FT%2014665-green?style=for-the-badge" alt="GB Standard" />
  <img src="https://img.shields.io/badge/License-MITNC--1.0-yellow?style=for-the-badge" alt="License" />
</p>

> **CAXA 2025 x64 适配说明（本 Fork）**：本仓库 fork 自 `Kenrohoro-hub/caxa-mcp`，已针对 **CAXA CAD 电子图板 2025 x64（`25.0`）** 完成源码与构建脚本适配（兼容 2025 / 2027）：
> - `caxa_mcp/native.py`：宿主主版本号检查放宽为支持 `25`（CAXA 2025）与 `27`（CAXA 2027）；
> - `caxa_mcp/caxa_controller.py`：优先通过 `CAXA_PATH` 与注册表自动定位本机最高版本 `CDRAFT_M.exe`（默认支持 `2025` / `2027`）；
> - `native/circle_probe.cpp`：针对 CAXA 2025 CRX SDK 缺少 `CRxDbPartNo::getPartItemCount`/`getPartItemTxtAt` 的差异，在 `CAXA_CRX_2025` 编译宏下改用 `CRxDbEntity::explode()` 提取序号文本，与其余 87 项 CRX API 保持完全一致；
> - `native/build.ps1` & `native/NativeProbe.vcxproj`：支持 Windows 内置 PowerShell 5.1+、自动识别 `CRX_PATH_2025_x64` / `CRX_PATH_2027_x64` SDK，并将 2025 产物输出至 `build/native-2025(-candidate)/CaxaNativeControl.crx`（需本机安装 MSVC v142 x64 + MFC + Windows 10 SDK 编译 `.crx`）。
> - `caxa_mcp/delivery.py`：未配置 `CAXA_REPORT_PYTHON` 时自动回退到已安装 `reportlab`/`pypdf` 的当前 Python 环境，免手动配置环境变量即可使用轮廓 PDF / 合订功能。

<p align="center">
  <b>面向国产工业 CAD 软件「数码大方 CAXA CAD 电子图板」的 Model Context Protocol (MCP) 服务端。</b><br>
  让 AI Agent 通过统一的 MCP 工具入口完成机械制图、参数化建模与工程图纸自动化处理。
</p>

---

## 项目简介 / Overview

**CAXA-MCP** 是一个 Windows 优先的 MCP 服务端，把离线 DXF/EXB 解析、CAXA CAD 2027 官方 CRX 控制、工程审查和 PDF 交付流程统一到一个 Agent 可调用的工具集里。它不是独立 CAD 软件，也不会伪造 EXB 版本或把改名扩展名当成格式转换。

**CAXA-MCP** is a Windows-first Model Context Protocol server for CAXA CAD. It combines offline DXF/EXB inspection, official CAXA CAD 2027 CRX workflows, engineering checks, BOM/assembly analysis, and verified PDF delivery behind one Agent-facing interface. It is an automation bridge, not a standalone CAD editor.

### 能做什么 / What it can do

- **生成与修改图纸**：离线生成 DXF，绘制直线、圆、圆弧、多段线、文字、尺寸和参数化机械零件；在原生流程中创建、读取和另存 EXB。
- **维护工程信息**：读取、填写或显式清空标题栏/图框字段，批量维护图纸名、图号（编号）和阶段标记；读取、修改、导出明细表/BOM，并按需增加、删除或重排普通二维明细行。暂不增删明细列。
- **批量工程处理**：审查图纸集合、比较版本、分析装配用量与反查、识别标题栏模板、批量另存和发布经过核对的副本。
- **输出与交付**：按 A0–A4 图幅批量打印 PDF，默认使用“极限图形 + 自动填满”，可按 A3/A4 等幅面分目录和合订，支持回读、缺页诊断与交付核验。
- **版本转换**：通过官方 CRX 的 `saveAs(..., CRxDbExbVersion)` 批量转换受支持的 EXB 目标版本；不支持的版本会明确拒绝。
- **可审计的安全流程**：默认面向可写副本工作，使用预览、修订号、磁盘读回和重开核验，避免把未确认的结果直接覆盖到原图。

### 能力边界 / Capability boundary

| 能力 | 只需 MCP 与 Python | 需要 CAXA CAD 2027 + 官方 CRX |
| --- | --- | --- |
| DXF 生成、读取、几何检查与部分修改 | ✅ | — |
| EXB 离线定位、读圆、读文字、读部分标题栏/BOM 缓存 | ✅ | — |
| 原生 EXB 打开、当前图页读取、标题栏/图框/BOM 写回 | — | ✅ |
| EXB 版本转换、原生批量打印 PDF | — | ✅ |
| PDF 回读、图纸对比、交付报告与 Excel 导出 | ✅ | 可选 |

> 原生 EXB 写入不是直接修改二进制文件，而是由 CAXA 官方 CRX 在独立数据库/工作副本中执行并通过 MCP 读回核验。第一次接入时请先调用 `caxa_status`，确认 `plugin_connected=true`、`state=ready`。

> **当前候选源码**：MCP `1.7.0.dev0` / CRX `1.5`，仍为 `64` 个工具。改进批量转版校验、重复序号统计、打印回执恢复、标题栏版式核验和二维图元保护。下方同时提供 1.5 候选包和上一版便携包；本轮尚未通过 A3/A4 整图打印实机验收。

## 📸 效果展示 (Showcase)

以下全套 12 个机械零件图纸（A1 图幅 841×594 mm，含标准图框、国标标题栏、技术要求、45°剖面线、尺寸与公差标注）**由 CAXA-MCP 自动化绘制**（历史展示图）：

![CAXA MCP Showcase](docs/exp1_preview.png)

### 局部放大与高对比度细节

严格遵循 GB/T 14665 机械制图规范，采用高对比度纯白轮廓线与文字、醒目青色尺寸与剖面线、鲜红中心线、鲜黄虚线：

![Detail Zoom](docs/zoom_parts_1_2.png)

---

## 🌟 核心特性 (Key Features)

- **完整工程自动化工具集**：当前服务提供 64 个 MCP 工具，覆盖离线 DXF/EXB、原生 CRX 控制、标题栏与明细表、几何检查、工程审查、装配统计、PDF 出图和交付核验。
- **同一 MCP 入口接入官方 CRX**：CAXA 2027 加载模块后，Agent 无需模拟按键即可打开 EXB、切回已打开的文档、读取标题栏、图框、明细表和独立圆，并在副本中填写已有字段、[修改明细表单元格](#修改原生明细表单元格)。开发版还支持[Excel 联动明细和零件图](#用一张-excel-联动明细表和零件图)、[明细增删排序、换图框和独立圆改径](#原生明细行图框模板与圆径)，以及[整批预览、填写和按图号另存](#批量填写和按图号另存)。另保留 EXB 工作副本流程：离线查圆、准备副本、请求窗口保存、磁盘读回核验。
- **严格符合国家标准 (GB/T)**：
  - 图层、线型与线宽规范完全符合 **GB/T 14665**（粗实线 0.35mm、细实线 0.18mm、红点画中心线、黄虚线、青色尺寸线）；
  - 国标标准图框与标题栏符合 **GB/T 10609.1**（180mm × 56mm 标准签字栏与分区）；
  - 完美适配 A0、A1、A2、A3、A4 横竖版图幅。
- **CAXA CAD 深度进程与窗口联动**：
  - 从环境变量或 Windows 安装信息定位 CAXA 电子图板（`CDRAFT_M.exe`）；
  - EXB 默认经 CRX 打开，并核对活动文档完整路径；DXF、DWG 与生成预览仍用窗口路线；
  - 自动预览打开带版本编号的临时 DXF，生成工具可继续写源 DXF；
  - 可保存 CAXA 窗口 PNG，也可通过 MCP 直接返回 PNG。
- **解决字体缺失弹窗**：
  - 内置 `Standard` 样式映射至 CAXA 原生 `ACADTXT.SHX`；
  - 中文文字样式映射至 `SimHei` 黑体，彻底杜绝 CAXA 打开 DXF 时的“缺少字体”弹窗提示。
- **开箱即用的参数化机械零件**：
  - 一键生成多级阶梯轴（带倒角、键槽、中心线及直径标注）；
  - 一键生成管道法兰盘（PCD 螺栓分度圆均布、螺栓孔、侧视剖面）；
  - 一键生成矩形带孔安装底板（多孔阵列、双向剖视图）。

---

## 🏗️ 架构设计 (Architecture)

> **DXF** 可离线出图和改图。**EXB** 用 [CAXA 2027 CRX](native/README.md) 打开与读图，用 `ezexb` 做离线定位和读回核验。CRX 0.7 起可填写标题栏和图框，0.8 起可修改明细表单元格，0.9 起支持明细行操作、换图框和独立圆改径。当前候选服务配合 CRX 1.5 可[清空指定字段和批量改图号](#显式清空和整套改图号)。原生写入需要图板运行，但不用激活目标文档；在独立数据库中修改、另存并重读。不直接修改 EXB 二进制，不覆盖原件。

```mermaid
graph TD
    AI[大模型客户端 / AI Agent<br>Claude Desktop / Cursor / Antigravity]
    -->|JSON-RPC via stdio| Server[CAXA FastMCP Server<br>caxa_mcp/server.py]
    
    subgraph CAXA_MCP [CAXA-MCP Core]
        Server --> Workflow[离线生成／查图／改图]
        Workflow --> Engine[CAD Engine<br>图框、标题栏和法兰几何]
        Workflow -->|读取、另存、读回核验| DXF[DXF 文件]
        Server --> NativeCheck[EXB 查图、准备副本、读回核验]
        NativeCheck -->|只读| EXB[EXB 工作副本]
        Server --> CRX[CAXA 2027 CRX 模块]
        Server --> Controller[CAXA 窗口操作]
    end

    CRX -->|SDK 打开 EXB、查询当前页、在独立数据库填写副本| CAXA[CAXA 电子图板]
    Controller -->|DXF 或 DWG 预览、截图| CAXA
    DXF -.->|按需打开副本| CAXA
    CAXA -->|编辑并原生保存| EXB
```

---

## 用 CRX 新建原生 EXB

使用 CAXA 2027 x64 和 [CRX 1.5 候选模块](native/README.md)，先检查 `caxa_status` 中的 `actions.create_native_exb.available`。旧版 1.0.0 便携包不包含此接口。

`caxa_create_native_exb` 接收 `output_path`（新文件的绝对路径）和 `entities`。第一次只预览；核对内容后，原样带回 `preview_id` 才写图。例如：

```json
[
  {"type":"line","start":[0,0],"end":[80,0]},
  {"type":"circle","center":[15,25],"radius":6},
  {"type":"arc","center":[40,25],"radius":12,"start_angle":270,"end_angle":360},
  {"type":"text","insert":[26,8],"height":3.5,"text":"安装板 A"}
]
```

点为二维图纸坐标，角度以度为单位，按逆时针递增；整圆用 `circle`。每次 1–64 项，编码后至多 4000 字节。可传 `template_path` 以已保存、无签批的单页 EXB 为底图追加，不是替换图框的 `.cfm`。底图、图元或路径变化须重新预览。保存后用 CRX 重新打开，核对新增图元、原有独立圆、表和框线；不检查底图所有几何或排版，不更新既有标注。不会覆盖原图或激活目标文档。回执不明时只查原请求，不重发。

### 尺寸、中心线和剖面线

CRX 1.1 的 `draft_annotations` 在上面的 `entities` 中增加以下类型。图板按实际尺寸定义点生成标注，不能覆盖显示值；不与已有孔或约束自动关联。

| `type` | 参数 | 说明 |
|---|---|---|
| `aligned_dimension` | `start`, `end`, `offset` | 对齐尺寸。偏移量左正右负，方向从起点指向终点。 |
| `diameter_dimension` | `center`, `radius`, `angle` | 直径尺寸，角度从正 X 轴逆时针算，使用图板默认引线。 |
| `centerline` / `thin_line` | `start`, `end` | 分别使用既有中心线层、细实线层。缺层或受保护时不发布。 |
| `section_lines` | `lower_left`, `upper_right`, `pitch`, `angle` | 矩形内等距平行细线，间距为垂直距离，角度只支持 45 或 −45 度。不是关联填充，不识别内部孔洞。 |

`expanded_count` 是矩形剖面线展开后的总图元数，仍限 64 个。`caxa_inspect_native_profile` 可重读简单单页 EXB 的图元及尺寸定义点；`definition_length` 是两点的几何距离，不是屏幕上的标注文字。遇到其他对象、受保护图层或超限即停止。`caxa_preview_exb(source="native_file")` 可以显示这些文件的平面轮廓，不显示尺寸或文字，不能混用离线定位编号。

### 参数化 EXB 零件

`caxa_generate_native_part(output_path, part_type, params, origin, template_path, preview_id)` 使用同一预览和保存流程。`origin` 默认 `[0,0]`。参数按图纸单位；下表只生成单视图轮廓，不会把 PCD 画成加工圆，不推断厚度、侧视图或孔深。可选底图不检查与既有图形的碰撞。

| 零件与原点 | `params` 示例 |
|---|---|
| `flange` 圆心 | `{"outer_d":160,"inner_d":50,"pcd":120,"bolt_d":14,"bolt_num":8,"start_angle":22.5}` |
| `mounting_plate` 左下角 | `{"length":200,"width":120,"corner_radius":10,"hole_margin":15,"corner_holes_d":11,"center_hole_d":50,"rows":2,"columns":3}` |
| `stepped_shaft` 左端轴心 | `{"steps":[{"d":30,"l":40},{"d":45,"l":60},{"d":35,"l":40}],"chamfer_left":1,"chamfer_right":2}` |

默认法兰 4 孔、起始角 0°，底板 2×2 孔、无中央孔和圆角，轴端不倒角。拒绝孔相切、越界、圆角干涉及吞掉轴段的倒角。若当前格式无法离线预览，用 `caxa_inspect_native_design` 读取成品，不要将离线失败解释为图纸为空。

### 用 Excel 生成一组 EXB

1. `caxa_export_part_parameters(output_path)` 在新 `.xlsx` 中生成法兰、安装板和阶梯轴三张表，每张一行示例。修改示例或复制行；删除不需要的页或示例行，**留下的每行都会出图**。保留表头和顺序。文件名不带路径和扩展名，所有页合计 1–32 个不重名的输出。
2. 使用实际图纸单位。法兰原点为圆心，安装板为左下角，轴为左端轴心。轴段按 `30×40；45×60；35×40` 填写（直径×长度），不使用公式、宏或外链。输入值为字面数字或十进制文本，示例值不是推荐设计参数。
3. `caxa_generate_part_series(workbook_path, output_folder, template_path)` 预览每个文件及几何参数，`output_folder` 必须是不存在的新目录。可不传母版；传入时在同一份未签批单页 EXB 的独立副本上分别添加轮廓，不拉伸母版，也不自动改图号。核对后原样带回 `preview_id`。需有本机工作簿组件，实际写图另需支持 `draw_copy` 的图板。
4. 整批通过原生重开、逐图元核对和输入复查后，一次发布目录及 `changes.json`。失败不发布部分结果；回执不明只查原 `request_id`，不要重跑。

## EXB 批量打印 PDF

**用 `caxa_batch_print_pdf` 打印完整工程图。** 它走 CAXA 自带的 `EXB To PDF.drv`，不同于下文 `caxa_prepare_delivery` 的 1:1 轮廓核对页。按已保存单页 EXB 的标准图幅（A0–A4）和方向选纸，固定 **输出图形：极限图形；映射关系：自动填满**，图形方向自适应。沿用图板的颜色、线宽等样式，不向实体打印机发送任务。自动填满会缩放，不适合直接按 PDF 量取实物尺寸。

直接对 Agent 说：「把这个文件夹和子目录中的 EXB 全部打印成 PDF，按图幅分开保存，再出一本合订 PDF。」或「只印 A3 和 A4，按图幅放两个文件夹，各合订一本，再给我一本全套。」后者可用：

```json
{
  "folder_path": "<PROJECT_ROOT>/待印图",
  "paper_sizes": ["A3", "A4"],
  "book_by_paper": true,
  "book_name": "全套图纸.pdf"
}
```

| 参数 | 效果 |
| --- | --- |
| `folder_path` | 必填，EXB 所在项目目录的绝对路径。默认只查本层。 |
| `output_folder` | 默认 `<原图目录>/PDF`；也可指定其他绝对路径。可用已有目录，缺少的目录在输出时创建。 |
| `group_by_paper` | 默认 `true`：例如 `PDF/A3/端盖.pdf`、`PDF/A4/挡圈.pdf`，同幅横竖版放一起。设为 `false` 时平放在输出目录。 |
| `recursive`、`files` | `recursive=true` 包含子目录。可用 `files` 指定相对路径列表和合订顺序；不传时按路径排序。扫描范围最多 128 张、256 MiB。 |
| `paper_sizes` | 省略即全部，或指定如 `["A3"]`。对 `files` 选定范围按实际图幅过滤；不按文件名猜测。不接受空列表、重复或未知图幅。 |
| `book_by_paper` | 默认 `false`。开启后按幅面各出一本，如 `PDF/A3/A3合订.pdf`、`PDF/A4/A4合订.pdf`；平放时分册也放输出根目录。各册保持选图顺序，不拆横竖版。 |
| `book_name` | 可选，如 `全套图纸.pdf`。根目录另存一本，包含筛选后所有图纸。可与分册同时使用；单张 PDF 仍保留。 |

**使用条件**：候选服务 1.7.0.dev0 和 CRX 1.5，运行一个空闲的中文版 CAXA 电子图板 2027 x64，保留一个已打开的图页。检查 `caxa_status.actions.batch_print_pdf.available`。需本机已有 `pypdf`、`pypdfium2` 和 `Pillow` 的 Python；可将 `CAXA_REPORT_PYTHON` 指向其 `python.exe`。不启动图板也能从 `caxa_status.plot_pdf` 单独检查整图 PDF 组件。未指定解释器时，先检查默认报表环境，再试 MCP 自身的 Python；若已指定则只检查指定路径，不自动换用其他环境。组件可用不代表驱动和保存框实测通过。旧版 1.4 便携包没有这个入口。

1. Agent 首次调用预览，核对扫描数 `scanned_count`、实际输出图数 `file_count`、图幅统计 `paper_counts`、跳过清单 `skipped`、每张 `paper_mm`、方向及 `output_path`。`books[].pages` 从 1 起对应筛选后 `drawings` 的顺序；无匹配图纸时返回 `no_matching_paper`，不打印。按已指定要求自动核对后，原参数加 `preview_id` 调用。预览不打印、不建输出目录。更改文件（包括跳过的文件）、范围、顺序或位置需重新预览。遇到目标重名、已有同名 PDF、多图页、加长或自定义图幅会停止，不覆盖、不猜纸型。
2. 图板依次打开临时副本、显示打印与保存对话框、关闭副本并切回原图。不要同时操作图板。批量期间临时关闭驱动的自动打开 PDF 选项，原来开启时逐张恢复；图板可能记住最近的纸张和打印选项。不读取未保存改动，不写原图。
3. 逐张检查驱动标识、页数、实际纸幅和非空白渲染；合订本逐页与单张渲染比对。全部核验通过后才开始另存。仅 `state="batch_verified"` 表示整批完成。发布途中目标变化或写入失败，`partial_publication` 列出已写出的 `published_files`。如返回 `outcome_unknown` 或 `cleanup_pending`，不要自动重打，先查原 `request_id` 和图板窗口。

### 增量打印与缺页补打

`caxa_publish_plot_set` 用 `previous_folder` 指向上一次完整出图目录，并把本次结果发布到一个新的 `output_folder`。它按源图摘要、图幅、方向和打印参数判断 `reuse`、`changed`、`replace_missing`，只向 CAXA 发送新增、变更或缺失的页面；总册、分册和 `plots.json` 会重新核对后发布。先看 `state="preview"`、`print_count`、`reuse_count`、`changed_pages`，再用同样参数附 `preview_id` 执行。断点中的未知回执只能查询原 `request_id`，不能自动重打。


## 批量转换 EXB 版本

使用 `caxa_batch_convert_exb_version` 将一批已保存的 EXB 通过 CAXA 2027 官方 CRX
`CRxDbDatabase::saveAs(..., CRxDbExbVersion)` 转换到指定版本。工具只转换官方枚举已确认的
`2011`、`2013`、`2015`、`2018`、`2022`、`2024`；`2025`、`2023`、`2021` 等未被当前 CRX
枚举支持的版本会直接拒绝，不会偷偷映射到其他版本。

调用流程固定为两步：

1. 首次调用传 `folder_path`、`output_folder`、`target_version`，可选 `files` 和 `recursive`，只扫描图纸并返回 `preview_id`。
2. 用完全相同的参数再次传入 `preview_id`。每张图都由 CRX 官方 `saveAs` 写出到临时目录，再由 CRX 重新打开读取；全部通过后才一次性改名发布到 `output_folder`。

原目录始终不覆盖，输出目录必须是输入目录外的全新目录，并保留相对目录结构。源文件在预览后发生变化、目标目录已存在、CRX 回执失败或回执不明时，整批不发布部分结果；`outcome_unknown` 只返回原 `request_id` 查询提示，不自动重试。

示例：

```json
{
  "folder_path": "<PROJECT_ROOT>/原图",
  "output_folder": "<PROJECT_ROOT>/EXB-2024",
  "target_version": "2024",
  "recursive": true
}
```

只有返回 `state="batch_verified"` 且 `published=true` 才表示整批已经通过 CRX 重新读取核验。此功能不处理窗口中尚未保存的修改。

## 整套图号联动修改

对 Agent 说：「把原图目录中的 `RS250` 前缀改为 `DEMO250`，同步图框和各级装配明细的编号，不改序号。按新图号命名，先给我逐图差异。」如果只改两张零件图，直接给出旧号和新号，工具会在指定目录内查找引用它们的装配图。

请使用开发版 `caxa_renumber_drawing_set`（CAXA 2027 x64，CRX 0.9 以上），先检查 `caxa_status.actions.renumber_drawing_set.available`。读取的是**磁盘上已保存的单页 EXB**。未保存的改动、范围外的装配图、自由文字和备注不参与联动。

```json
{
  "folder_path": "<WORKSPACE_ROOT>/原图",
  "output_folder": "<WORKSPACE_ROOT>/改号交付",
  "old_prefix": "RS250",
  "new_prefix": "DEMO250",
  "naming": "number",
  "include_pdf": false
}
```

- **二选一**：使用区分大小写的字面前缀，或把两个前缀参数替换为 `"number_map": {"RS250-2": "NEW-02", "RS250-10": "NEW-10"}`。后者按完整图号匹配，不会连带修改 `RS250-20`。编号必须用字符串，保留前导零。默认查本层，`recursive=true` 包含子目录；最多 128 张、256 MiB、4096 行明细。
- **核对预览**：用标题栏唯一的“图纸编号、图号、图样代号、图纸代号”定位。同值图框随改，缺少该格或该格为空则保持原样。明细表只改确认为图号的编号或代号列，保持序号、名称、数量、材料和引线不变。核对 `number_map`、`reference_count` 和各图 `changes`。缺号、重号、目标号已被占用、图框冲突、目标引用不唯一、疑似外购或仅文件名匹配等会阻止整批执行，查看 `problems` 和各图 `issues`，不会猜号。与本次改号无关的未匹配项不等于已核实，整套查漏请另用 `caxa_check_drawing_set`。
- **另存新目录**：替换示例路径为绝对路径，目标须在原图树外、父目录已存在、目标目录不存在。仅在 `state="preview"` 且内容确认后，才以原参数附 `preview_id` 再调用。不同规则、文件内容、路径或选项需重新预览。`naming` 默认为 `original`，另可选 `number` 或 `number_name`。所有图纸平放在同一层，重名不覆盖，未改的文件按原字节复制。
- **交付和回读**：`state="renumber_verified"`、`published=true`、`references_verified=true` 表示整套原生重读和内部引用核对通过；对改动过且有明细行的装配图还要看 `links_verified=true`。总有 `changes.json`，默认附 `图纸目录.xlsx`（含“改号明细”，需工作簿组件；不需要时传 `include_catalog=false`）。校验不通过不发布半套。遇到 `outcome_unknown`，只查原请求回执，不自动重发。
- **可选整图 PDF**：`include_pdf=true` 从改号后的 EXB 打印**全套**同名 PDF，与 EXB 放在一起。需中文版 CAXA 2027、CRX 1.4 和 [PDF 组件](#exb-批量打印-pdf)，图板空闲，建议只打开独立样图。按实际图幅、极限图形、自动填满打印；若需按图幅分组、分册，可先不附 PDF，再对成品目录用 `caxa_batch_print_pdf`。原生打印会切换窗口，返回原图页后可能显示修改标记，不替用户保存或关闭活动图。

## 整套交付与轮廓合订

开发版 `caxa_prepare_delivery` 先列出每份原件、交付名、复核提示、附件和阻止原因。输入、输出都传绝对路径，目标必须是输入目录以外**尚不存在**的新目录。核对全部条目后，原样重复参数并补上 `preview_id`。成功以 `state="delivery_verified"` 且 `published=true` 为准。整批复制的是已保存的 EXB 原字节，不填写字段、不改窗口、不覆盖已有文件。

**整理已有工程**：例如“把这批图按图号和图名另存，图号、图名、材料都要有，明细数量无法解析或重复序号就停，先给我看清单”。

```json
{
  "folder_path": "<PROJECT_ROOT>/待交图",
  "output_folder": "<PROJECT_ROOT>/交付副本",
  "source": "offline",
  "naming": "number_name",
  "required_fields": ["number", "name", "material"],
  "block_issues": ["invalid_quantity", "duplicate_serial"]
}
```

- 默认只读本层。`recursive=true` 会把子目录图纸汇入同一个输出目录；同名不覆盖也不自动加序号。上限 128 张单页 EXB、合计 256 MiB。默认保留原名，还可用 `number` 仅按图号命名。要求 `number` 时拒绝重复图号。
- `expected_template_id` 可指定 `caxa_scan_titleblock_templates` 在同一读取模式下返回的结构指纹，只核对可读字段结构，不代表图框外观相同。`block_issues` 接受 `caxa_check_drawing_set` 的问题代码，例如 `unmatched`、`name_differs` 和 `material_differs`。未指定为阻止项的提示按图汇总，不能据此认定工程完整。离线读取依赖显示缓存；需要原生字段时改用 `native_file`，不自动混读。
- 默认另带 `图纸目录.xlsx` 和 `changes.json`。清单列出规则、图纸源与输出摘要、附件摘要。若无本机工作簿组件可传 `include_catalog=false`，仍保留清单。预览后变更输入、规则或输出位置须重新预览；生成或复核失败不发布半套文件。

**从无母版的 Excel 系列出图生成附件**：保留 `caxa_generate_part_series` 原目录内 1–32 张 EXB 和配套 `changes.json`，确认绘图单位为毫米。例如“给系列图每张出一份轮廓 DXF 和 PDF，再按目录合订成带书签的 PDF”。

```json
{
  "folder_path": "<PROJECT_ROOT>/系列图纸",
  "output_folder": "<PROJECT_ROOT>/系列交付",
  "source": "series",
  "profile_units": "mm",
  "profile_formats": ["dxf", "pdf", "pdf_book"]
}
```

- `series` 不需要启动 CAXA。先比对文件名、原件摘要及系列清单中的图元和参数，然后按参数重绘轮廓，**不解析 EXB 原生图页**。仅用于可信的本工具系列目录，摘要不能证明清单来源。不可指定标题栏、模板或明细规则，不改名、不递归。用 `native_file` 生成附件时，另需 CAXA 2027 + CRX 1.1 原生图元与系列逐项匹配。两种方式均不接受任意图纸或带母版的系列。
- 三种附件可任选。DXF 以毫米重读直线、圆、圆弧；PDF 为 1:1 矢量轮廓核对页，自选 A4/A3 横竖向，超幅即停，不缩小。`pdf_book` 生成 `轮廓合订.pdf`，按原相对路径排序，逐页核对图名、页幅、笔数和书签目标，目录列出合订页码。这不是原图打印、DWG 转换或含尺寸、文字、图框的出图，也不会向打印机发送任务。
- PDF 使用本机独立 Python（`reportlab`、`pypdf`）和 Windows 微软雅黑。默认查找已有的本机报表环境，也可为 MCP 指定 `CAXA_REPORT_PYTHON` 的 `python.exe` 绝对路径。`caxa_status.profile_pdf` 只报告程序和字体位置是否存在，实际生成时才验证组件与输出。只做 EXB 或 DXF 时不需要 PDF 组件。

## EXB 标题栏、图框与明细表（开发版）

- `caxa_inspect_drawing_info(file_path, space_name, source)`：分别列出标题栏和图框的原始字段，含图号等同名项、比例、明细表目录和序号组。`source="offline"` 默认读磁盘；多页时必须指定准确的 `space_name`。离线仅识别图纸空间直接插入的 `*TITLE`、`*FRAME` 块，未发现不等同于没有。`source="native"` 读 CAXA 2027 已打开的指定 EXB 活动页，需加载支持 `read_sheet` 的 CRX；不会自动切图或回退。原生空序号见 `unresolved_groups`；超过 8192 个直接图元看 `callouts_truncated`。
- `caxa_read_bom(file_path, space_name, source, table_index, offset, limit, revision)`：按表返回表头、保留空格位的数据行及整表数量统计。第一页可省略页码参数；以相同参数、`revision` 和 `next_offset` 继续。表号与偏移从 0 开始，诊断中的行号从 1 开始。`quantity_total` 只有全部数量可解析、且未发现混合单位时才返回；材料空键代表未填写。不得跨表、跨单位或跨来源直接相加。
- 离线数据是已存的显示缓存；`reader_complete`、`diagnostics` 和 `unresolved` 提示局限。CRX 按当前图页的原生数据表读数，可能包含显示层没有的列及内部序号格式。两者均不展开合并行、隐藏项和多级装配；不是已审核的采购清单。

### 原生明细行、图框模板与圆径

例如对 Agent 说：“读取这张装配图，按我给的序号顺序排明细，保留原引线和序号；先给出前后对比，确认后另存，不改原图。”

**适用条件：** 已保存的单页 `.exb`，本地开发版含 `.[exb]` 依赖，CAXA 2027 x64 正在运行并[加载 CRX 0.9](native/README.md)。无需切换活动图，不读取窗口中尚未保存的修改。旧版工作副本流程仍可单独使用。

1. 用 `caxa_inspect_native_design(file_path, include_links=true)` 读取装配图，返回 `space_name`、`file_revision`、原生表头 `headers`、可见表头 `visible_headers`、明细行和序号引线。**只查圆或图框时省略 `include_links`**，不要求图中有明细表。`circles`、`rows`、`links` 分别分页，取对应 `next_offset`，后续带原 `file_revision`，`limit` 为 1–200。
2. 下表每个编辑工具都要传 `file_path`、`space_name`、`file_revision`、新文件 `output_path` 和对应参数。`preview` 只提供拟改内容 `change`，不创建成品。换框预览需在临时数据库试装；查关联和改行会生成临时兼容副本核对显示内容。
3. 确认后用**相同参数**加 `preview_id` 再调用。换图、换模板、换路径或改要求都要重做预览。只有 `state="design_verified"` 且 `published=true` 才算交付。结果为当前版 EXB，不覆盖文件。要接着修改，先重新读取上一份成品；收到不确定回执时按原 `request_id` 查询，不重发。

| 操作 | 工具及参数示例 | 限制与检查 |
| --- | --- | --- |
| 增行 | `caxa_edit_bom_rows`：`action="insert"`，`insert_at=2`，`values={"序号":"9","代号":"HM-9","名称":"试制件","数量":"1","材料":"Q235"}` | 位置从 1 开始。按原表头传文本，序号唯一且保留原有 `$` 前缀习惯。必填序号、名称和正数量，成对重量列可给单重，自动计算总重。不会自动画新引线。 |
| 排序 | `caxa_edit_bom_rows`：`action="sort"`，`serial_order=["2","1","3","4","5","6","7","8"]` | 提供**全部**原始序号，每项一次；整行和原生行标识一起移动，图上的序号和明细中的图号均不变。 |
| 删行 | `caxa_edit_bom_rows`：`action="delete"`，`delete_serial="9"`，`plain_2d=true` | 仅在确认是普通二维明细表后使用。通过重建表保留其他行标识，会丢弃合并及三维导入记录。不得用于关联三维数据。拒绝有引线的行、最后一行、隐藏或合并行。 |
| 换图框 | `caxa_replace_frame_template`：`template_path` 为同幅面同方向空白 `.cfm` 绝对路径（不超过 8 MiB） | 比较图框定义中直接直线的外接范围与指纹，不凭界面图幅值判断。保留同名非空值，字段重名、已有签批值、缺失需保留的字段、引入新文字或范围变化时停止。空字段可能随模板改变，预览对照 `old_fields` 与 `new_fields`。不替换标题栏。 |
| 改独立圆径 | `caxa_resize_native_circles`：`edits=[{"index":1,"center":[10,20,0],"old_diameter":8,"new_diameter":9}]` | 每次 1–16 个。使用本次读取的 1 起始编号、完整三维圆心和原直径，按图中单位，不四舍五入。不改块内圆、锁定、冻结或关闭图层。**不会同步修订尺寸文字、技术要求或约束**，应单独复核。 |

改行要求一张可核对的非空表，原生数据、显示单元格、可见列顺序、行标识、序号文字和引线关联必须吻合。不能解析时停止，不以“没读到”代替“没有关联”。原生快照、请求大小仍有上限（正文 4000 个 UTF-8 字节）。各操作会重读图页、比例、标题栏、图框、明细、序号、独立圆和图框直线，不等于已验证所有实体或排版。

### 修改原生明细表单元格

例如：“把这张已保存的装配图里，序号 3 的压片数量从 1 改为 3，材料从 Al 改为铝合金。列出改动，确认后另存新 EXB，不动原图。”

1. 运行 CAXA 2027 x64，[加载 CRX 0.8 或以上版本](native/README.md)。`caxa_native_status` 应包含 `edit_bom_copy`。使用 `caxa_read_bom(file_path=..., source="native_file")` 读取**磁盘上最后保存的版本**，取 `space_name`、`file_revision`、`headers` 和 `rows.items`。`file_revision` 不是用于翻页的 `revision`。
2. 调用 `caxa_update_bom` 预览。以下为官方 HM-00 样图示例，路径及版本号需换成实际值。`row` 是整张原生表中从 1 开始的行号（`rows.offset` 加本页从 1 开始的位置），不是显示序号。`serial` 和 `old` 须与原生读数逐字一致，包括 `$` 前缀、空格、空字符串。`column` 建议直接用 `statistics.column_roles` 中的原表头。数量也传字符串。

```json
{
  "file_path": "<PROJECT_ROOT>/HM-00.exb",
  "output_path": "<PROJECT_ROOT>/HM-00-明细修改.exb",
  "space_name": "Paper1",
  "file_revision": "<file_revision>",
  "edits": [
    {"row": 3, "serial": "3", "column": "数量", "old": "1", "new": "3"},
    {"row": 3, "serial": "3", "column": "材料", "old": "Al", "new": "铝合金"}
  ]
}
```

3. 核对 `changes`，保持参数不变并加上 `preview_id` 再调用。`no_changes` 不生成副本；只有 `state="bom_verified"`、`published=true` 且 `reopened_by_crx=true` 才表示新文件已发布。成品使用宿主当前 EXB 格式，复读请用 `source="native_file"`；离线库可能不能识别图页。

**限制：** 单图页，每次 1–16 格，原生请求正文最多 4000 个 UTF-8 字节。默认可改名称、材料、备注和数量；图号另需 `allow_code_change=true`，清空文本格另需 `clear=true`（见下）。不改序号、签批、计算列或行结构。数量的旧值须可解析，新值须为正十进制数；行内识别到已填或不可读的总计、总重、金额等列时拒改数量，不代算。重复序号、重复目标、旧值错、明显公式或关联表达式、底表与可见及可填写行数不一致均不发布。不会同步改动其他零件图，也不保证识别所有自定义公式或链接。

**核验范围：** 原生重开后逐格比较整表，并核对标题栏、图框、页名、页数、比例、序号对象快照和扫描图元数；这不等于完整几何、序号链接或排版核验。

### 用一张 Excel 联动明细表和零件图

使用已保存的单页 EXB、CAXA 2027 + CRX 0.8 或更高版本，以及下文的工作簿组件。统计报表和可回写填写表是两种不同的文件。

1. 调用 `caxa_export_bom_edit_excel(folder_path, output_path, files=None, recursive=False)`。目录和文件用绝对路径，`files` 可选，列出相对目录的装配图和配套零件图。默认纳入本层全部 EXB。最多 128 份、256 MiB、4096 行。选择范围决定可核对和可联动的图纸。
2. **只修改「明细填写」的黄色格，按文本填写**，可按整行排序。名称、材料、数量、单重、备注依原表列可用。不能清空或改序号、代号、关联文件、导出时的对比结果、公式和「导出底稿」。保存为 `.xlsx`。工作簿的「试算总重」只供查看，MCP 按原图单位用十进制独立计算，不使用公式缓存。支持单件/总计、单重/总重、单件重量/总重量、单件质量/总质量等明确成对列；数量或单重变更时才重算该行，缺失重量不当作零，不推断精度、不自动换算单位。遇到关联表达式、未识别的非空总计或需要舍入时停止。
3. 调用 `caxa_import_bom_excel(folder_path, workbook_path, output_folder, files=None, recursive=False, sync_titles=False)`。原图目录、范围和递归设置与导出一致，输出目录必须是原图目录之外、尚不存在的新目录。`source_issues` 是**修改前**的图号、名称、材料及重量等核对结果。检查 `drawings[].changes` 中的新旧值、自动算出的总重和零件图实际目标。`no_changes` 不创建输出。
4. 如需联动，**预览时就设置 `sync_titles=true`**。只把本次修改的名称和材料传给原图号唯一匹配的零件图标题栏；不按文件名猜图，不修改图号、签批或零件图重量。外购、标准件、配套不联动。改动行缺少匹配、目标字段有歧义、相同零件有不同建议值时停止。其他未调整的历史差异只报告。
5. 经确认，按原参数加上 `preview_id` 再调用。原图、表格、选择范围或输出改变须重新预览。每次按完整行分组提交，每个 CRX 请求最多 16 格、4000 字节，跨请求逐次重开检查。整批通过后才发布发生变化的 EXB 和 `changes.json` 修改报告，同名输出拒绝发布。核验不涵盖完整几何、字体、排版和全部关联关系。

### 导出明细表到 Excel

例如：“把这张 EXB 的第一张明细表导出为新的 Excel，列出材料用量、明确标为外购的项目和待核对项。”

`caxa_export_bom_excel(file_path, output_path, space_name=None, source="offline", table_index=0, revision=None)` 读取整张表，不受 `caxa_read_bom` 分页限制。传入同来源的 `revision` 可以锁定刚读过的版本。只接受已保存的 `offline` 或 `native_file`，不切换当前图。目标须是已有目录中的新 `.xlsx`。只有保存后逐格读回、源图未变并返回 `published=true` 才算交付。

- “原始明细”保留原列及文本、空格位、原行号；“计入数量”为可安全转换的数值，分组号对应“分类汇总”。图号、料号和序号按文本保存。分类依据为导出时的快照，图纸有变化请重新导出。
- 材料与采购各按单位分组，不能把两类小计相加。外购、自制、配套等只依据来源或备注中明确的标签，未标明不推断，冲突列为待核对。缺少数量、单位列有歧义、超出 Excel 精度、跨单位时不出误导性的合计。离线仅反映已存显示缓存，不展开多级用量。
- Excel 功能使用本机已有的工作簿组件，不需要打开 Excel。默认查找用户目录下 `.cache/codex-runtimes/codex-primary-runtime/dependencies/node`。也可将服务进程的 `CAXA_REPORT_NODE` 指向可信的该运行环境 `bin/node.exe` 绝对路径，旁边的 `node_modules` 必须有 `@oai/artifact-tool`。缺失时明确报错，不联网安装，不影响其他工具。每份最多 4096 行、128 列、32768 个原始单元格，报告输入不超过 8 MiB。

### 整套图纸核对

例如：“检查这个工程目录及子目录里的 EXB，列出重复图号、未匹配的代号和材料文字差异，另外保存 Excel。不要改图。”

```json
{
  "folder_path": "<WORKSPACE_ROOT>/样图目录",
  "recursive": true,
  "output_path": "<WORKSPACE_ROOT>/图纸核对.xlsx",
  "source": "offline"
}
```

**逐格核对阶段标记和图框**：例如「核对所有图纸的阶段标记是否为空、S、D，图框登记是否清空。列出不符的文件和原值。」先按模板确认字段原名，对 `caxa_check_drawing_set` 使用：

```json
{
  "folder_path": "<PROJECT_ROOT>/待交图",
  "source": "native_file",
  "expected_title_fields": {"阶段标记Ⅰ": "", "阶段标记Ⅱ": "S", "阶段标记Ⅲ": "D"},
  "expected_frame_fields": {"登记": ""}
}
```

`field_check_counts` 按文件统计 `matched`（相符）、`differs`（有差异）、`unresolved`（至少一格未能核实）。按区域、原名和文本精确比较，不忽略空格和大小写。最多 16 格；`""` 要求字段存在且内容为空，缺字段、重名、多块、读不到与实际内容不符分别报告。`issues` 和可选 Excel 的「待核对」列出差异。模板用“阶段标记S/A/B”时请改为实际字段名，不能直接套用示例。选择 `offline` 只能证明缓存中的值。

将同样两项期望值传给 `caxa_prepare_delivery` 并指定新输出目录，可在交付前强制核对；任一不符或无法核实就停止，查看各图 `blocked` 和 `field_problems`。无需再填 `block_issues`，不修改任何字段。`source="series"` 不支持此核对。

- `caxa_check_drawing_set` 要求一个明确的绝对目录，默认只检查本层。省略 `output_path` 即只读返回结果，不依赖工作簿组件。文件夹核对不会改图、改名、补图号或替用户保存。`offline` 读取显示缓存；`native_file` 通过 CRX 0.7 逐个读取已保存文件，宿主未连接、回执不确定时停止，不自动切换来源。
- 以可见标题栏的图号为依据，不用文件名补空值。图号去除两端空白并忽略大小写，保留前导零。对照明细的代号、图号等明确列，按**直接引用**检查，不把明细序号或型号当图号。不累计跨装配层级用量。文件名不同、重复图号、名称或材料文字不同仅列作核对线索，不判断牌号是否等效。
- `matched` 表示唯一图号匹配，仍可能有文字差异。`filename_only` 表示只有同名文件，`multiple_matches` 表示未能唯一定位，`unmatched` 只表示本次范围内没有匹配图号，不等于确认缺件。明确外购、标准件、配套来源及常见标准代号单列，不当作缺图。
- `scan_complete` 表示是否走完指定目录，不表示完整解码。看 `state`、`read_count`、`review_required`、`issues` 及各图 `diagnostics`。多页、读图失败、隐藏表、无法定位的行和列歧义等会标为 `drawing_set_partial`。没有读到表不证明图中没有表。问题数按提示统计，一行可能有多项提示。
- 可选的新 `.xlsx` 包含图纸目录、有明细时的明细关联和有问题时的待核对清单；不受返回分页限制。Excel 表序号和原行从 1 开始，工具的 `table_index` 从 0 开始。翻页时传首次 `revision`、`issues.next_offset` 作为 `offset`，省略 `output_path`；文件变化后需重查。
- 单次最多 128 份 EXB、合计 256 MiB、4096 个目录项和 4096 行明细。超限拒绝，不截断出表；递归不跟随链接或联接点。工作簿依赖和另存规则同上。

### 在不切换活动图的情况下填写副本

运行 CAXA 2027 x64 并[加载 CRX 0.7 或以上版本](native/README.md)，源码环境需要 `.[exb]`。读取模式 `source="native_file"` 在独立数据库中打开磁盘副本，适用于新 EXB、离线库无法识别图页的文件。**只用文件最后一次保存的内容**，不是窗口中尚未保存的改动。若要处理窗口版本，请先确认已保存。程序不会替你保存当前文档。

例如告诉 Agent：**“读这张已保存的 EXB，把标题栏材料名称改成 Q235，图框不变。先列出新旧值，再另存到一个新文件，重开检查。”**

1. `caxa_inspect_drawing_info(file_path=..., source="native_file")` 获取实际 `space_name` 和 `title` / `frame` 字段。图框与标题栏的同名字段分别指定，不按位置猜测。图幅宽高在跨文件时不可靠，暂不返回或核验。
2. `caxa_update_titleblock` 首次传入下列参数得到 `preview` 和 `preview_id`。只预览，不交付文件。再次传**相同参数**并加上该 `preview_id`，才会生成新文件。使用目标机器的真实绝对路径代替占位符。

```json
{
  "file_path": "<PROJECT_ROOT>/样图.exb",
  "output_path": "<PROJECT_ROOT>/填写副本.exb",
  "space_name": "Paper1",
  "title_fields": {"材料名称": "Q235"}
}
```

3. 如需填写图框已有属性，另传 `frame_fields`，例如 `{"登记":"A01"}`。单图页按精确字段名填写非空单行文字，或用专门的清空参数，合计最多 16 处。常见签批字段既不代填也不清空。仅更新文字，不替换模板、不改变实际比例。源图变化、同名字段歧义、已有输出、回执不确定或重读不符时不发布。
4. 只有 `state="fields_verified"` 且 `published=true` 才表示成功。结果使用宿主当前 EXB 格式，旧版兼容性未验证。已检查保存后重读的标题栏、图框、图页、比例、明细表、序号快照及扫描数量，不等于全图几何、标注或视觉排版通过。原生表和离线显示层的空值与序号可能不同。

### 显式清空和整套改图号

以下是逐图指定字段和明细行的做法。要按新旧图号自动查找所有受影响的装配图，请用[整套图号联动修改](#整套图号联动修改)。

使用服务 1.4 或更新版本。先看 `caxa_status.actions`：清空标题栏或图框需 `clear_fields.available`，清空明细文本需 `clear_bom.available`，改图号需 `edit_bom_code.available`。清空要求 CRX 1.2 的 `explicit_clear`。旧版便携包、已启动的旧 MCP 进程不会自动获得新参数。所有修改只针对已保存的单页 EXB 副本，先预览，再用原参数和 `preview_id` 确认；不要自动改用鼠标键盘。

**阶段标记。** 先用 `caxa_inspect_drawing_info(source="native_file")` 确认当前模板三个字段的原名。以下例子用于 `caxa_batch_update_titleblocks`，将三格分别设为空、S、D，其他格不动：

```json
{
  "folder_path": "<WORKSPACE_ROOT>/原图",
  "output_folder": "<WORKSPACE_ROOT>/SD副本",
  "recursive": true,
  "naming": "original",
  "clear_title_fields": ["阶段标记Ⅰ"],
  "title_fields": {"阶段标记Ⅱ": "S", "阶段标记Ⅲ": "D"}
}
```

`clear_frame_fields` 同理。单图 `caxa_update_titleblock` 也支持这两个清空列表。普通赋值不能传空串或全空格。未指定的字段保持原样，已经为空的格不重复写入。字段不存在、不可读、重名、签批、重复清空、同时要求填写与清空都会阻止交付。不能把空白的 Excel 格当作清空指令。批量参数可以放在公共层或 `files` 中的单张图下。递归选图时成品仍集中在一层，同名冲突会阻止交付。

**明细图号不是序号。** 例如 `序号 | 编 号 | 名  称 | 数量 | 备注`，第一列 `serial` 标识行，第二列 `code` 才是图号，第三列 `name` 是零件名称。用 `caxa_read_bom(source="native_file")` 取原始表头、页名、`file_revision` 和每行数据。`statistics.column_roles` 给出各角色的原表头。只在识别表头时忽略排版空白，不会去掉图号里的空格或前导零。若多个列名都可能是图号，不猜选。旧式样图只有“编号”且内容明确是原生 `$1` 等行序号时，该列受保护。

在 `caxa_update_bom` 里设置 `allow_code_change=true` 并传入 `edits`，可按行改图号。清空名称、材料、备注或获准修改的图号时用 `clear:true` **代替** `new`，不能两者同时传。不清空数量、序号、计算列。改图号需 CRX 0.9 以上、可解析显示表和行关联，输出会额外复核全部原生行 ID、可见列及引线；不改其他图上未指定的内容。

**同批改装配图和零件图。** 在 `caxa_batch_update_titleblocks` 的每张装配图下增加 `bom`，字段与 `caxa_update_bom` 的对应参数相同。每张最多 16 格明细，另可有 16 处标题栏或图框变更。以下图号映射必须来自实际需求，不按文件名推测，也不自动联动选区外的零件图：

```json
{
  "folder_path": "<WORKSPACE_ROOT>/原图",
  "output_folder": "<WORKSPACE_ROOT>/改号副本",
  "naming": "original",
  "files": {
    "装配.exb": {
      "title_fields": {"图纸编号": "XB-00"},
      "frame_fields": {"图纸编号": "XB-00"},
      "bom": {
        "space_name": "model",
        "file_revision": "<从本图原生明细读取>",
        "allow_code_change": true,
        "edits": [
          {"row": 1, "serial": "1", "column": "编 号", "old": "A-01", "new": "XB-01"},
          {"row": 1, "serial": "1", "column": "备注", "old": "待确认", "clear": true}
        ]
      }
    },
    "支架.exb": {
      "title_fields": {"图纸编号": "XB-01"},
      "frame_fields": {"图纸编号": "XB-01"}
    }
  }
}
```

确认前逐图核对 `changes` 的 `old`、`new`、`clear` 及目标行列。改图号的成品须有 `links_verified=true`。各次中间保存不发布，整批重读、逐项核对后才生成新目录。只要有一张不符就不交付半套图纸。

### 批量填写和按图号另存

例如：“把这批已保存的 EXB 的单位名称统一填成‘批量填写示例’，机体登记 A01、端盖登记 A02。按图号和图名另存。先列出改前、改后和文件名，等我确认。”

调用 `caxa_batch_update_titleblocks`，把占位符换成绝对路径。输出目录须在输入目录之外，父目录已存在，**输出目录本身不能已存在**。先不传 `preview_id`：

```json
{
  "folder_path": "<WORKSPACE_ROOT>/待填写",
  "output_folder": "<WORKSPACE_ROOT>/填写副本",
  "title_fields": {"单位名称": "批量填写示例"},
  "frame_fields": {"登记": "A01"},
  "files": {
    "RS250-1.exb": {},
    "RS250-2.exb": {"frame_fields": {"登记": "A02"}}
  },
  "naming": "number_name"
}
```

- **选图**：给出 `files` 时只处理列出的相对路径。`{}` 表示沿用公共值，逐图字段覆盖同名公共值。省略 `files` 才是目录内全部 EXB。默认只看本层；子目录用 `recursive=true` 和 `子目录/图纸.exb`。目录扫描上限与整套图纸核对相同，输出放在同一层。
- **命名**：`number_name` 按填写后的标题栏生成 `RS250-1-机体.exb`，`number` 只用图号，`original` 保留原文件名。保留前导零；文件名里的换行标记和 Windows 非法字符替换为短横线，不改图内原文。要求的图号或图名缺失时不拿旧文件名补，不自动加序号避让重名。
- **只改名**：省略所有填写字段，`source="auto"` 会读离线显示缓存；注意 `reader_complete` 不代表所有图元可读。新版 EXB 无法离线读取时，明确改用 `source="native_file"`。有填写要求时 `auto` 直接用原生读取；不允许用 `offline` 改字段。填写限制、格式及核验范围同单张副本。
- **审核**：逐张核对 `drawings` 里的 `file`、`changes`（`old` / `new`）、`output_name`、`action` 和 `issues`。`batch_blocked` 不发放确认号，需先处理问题或明确缩小范围。`preview` 不产生交付文件。确认后用**相同参数**加返回的 `preview_id` 再调用；换图、换输出、改字段或文件内容变化都须重做预览。
- **交付**：`fill_copy` 或 `edit_bom_and_fields` 用 CRX 保存并重开；`byte_copy` 表示没有实际字段变化，原样复制，不转换 EXB 版本。逐份核对暂存文件和源图后，才在 Windows 一次性发布整个新目录。仅 `state="batch_verified"` 且 `published=true` 算成功。接收不确定回执时按 `request_id` 查询，不要重发。若有 `cleanup_pending` 或 `staging_cleanup_pending`，它们指向待核实的临时目录，不是交付结果。

### 识别企业模板并对比字段

例如：“把这个目录里的图纸按标题栏和图框字段分组，拿我指定的样图作参照。列出缺少、新增、重名和不可填的字段，把‘院校名称’也识别为单位。先给我报告，不修改图纸。”

`caxa_scan_titleblock_templates` 只读取已保存的单页 EXB。将占位符换成绝对路径。下面的 `reference_file` 是输入目录中的相对路径，`output_path` 是新的对比报告，可省略：

```json
{
  "folder_path": "<WORKSPACE_ROOT>/待检查",
  "recursive": true,
  "reference_file": "RS250_R2/RS250-1.exb",
  "aliases": {"company": ["院校名称"]},
  "output_path": "<WORKSPACE_ROOT>/模板字段对比.xlsx"
}
```

1. **分组。** 标题栏和图框分开统计。按可见字段的准确名称、重复次数、可填状态及可见/隐藏块数量分组，忽略文字内容、排列次序、图页名和对象编号。`T01` 等只用于本次清单，`template_id` 才是字段结构标识。分组相同不代表图幅、线框、位置、企业归属或外观相同。隐藏块不参与填表。
2. **对比。** 指定参照图后，`difference` 分别给出 `missing`、`extra`、`changed`（次数或可填性变化）、`block_counts_changed`。按原名比对，即使“图号”和“图纸编号”都表示编号，也会显示名字差异。未指定就只分组，不猜标准。报告首页统计差异，「字段对比」按区域列出明细，「图纸索引」标明来源与未完整解析的文件。报告不可用来回写。
3. **匹配。** `mapping` 提供标题栏 `number`（图号）、`name`（图名）、`material`（材料）、`company`（单位）和图框 `registration`（登记）。`aliases` 每项可补充 1–16 个精确原名，只在本次扫描中有效，不改全局配置或自动命名规则。多个候选、同名重复、签批保护、原值不可读或块不唯一时不猜填。`sections` 列出可选字段和不可选原因，不返回图纸填入的原文。
4. **按组导出。** 检查 `groups.items` 中的 `files`、`mapping` 和 `export_args`。把选中组的 `export_args` 原样传给 `caxa_export_titleblocks_excel`，另加新 `output_path`。只预选唯一匹配的字段，可按原名调整 `title_fields`、`frame_fields`；无匹配时 `export_args` 为空，需自行选列。保留 `expected_template_id`，若结构已变则拒绝导出。后续按[填写流程](#用-excel-批量修改标题栏和图框)预览、确认、另存；若企业图号或图名不属于内置命名字段，用 `naming="original"` 保留文件名。

默认 `source="offline"`，`partial_offline_reads` 表示整图解析不完整，未读到不等于原图没有。可用 CAXA 2027 + CRX 0.7 的 `source="native_file"` 复查。`templates_partial` 的 `errors` 列出未分组图纸；原生请求未完成时停止扫描，不把不完整结果交给导表步骤。`files` 可限定相对路径，参照图必须在选择中。目录上限同批量填写。默认每页 5 组，`limit` 为 1–20；后续页用原参数、`revision` 和 `groups.next_offset` 作为 `offset`，不再传 `output_path`。首份报告包含全部组，对比明细上限 4096 行。

### 用 Excel 批量修改标题栏和图框

可以直接告诉 Agent：“把待填写文件夹里的 EXB 导出成一张表，我填完后再检查哪些图改了。先给我看每个字段的新旧值和文件名，等我确认后只另存改过的图，不动原图。”

**1. 导出。** 调用 `caxa_export_titleblocks_excel`。以下示例选择两项标题栏字段和一项图框字段。把占位符替换为实际绝对路径：

```json
{
  "folder_path": "<WORKSPACE_ROOT>/待填写",
  "output_path": "<WORKSPACE_ROOT>/标题栏与图框.xlsx",
  "title_fields": ["图纸编号", "单位名称"],
  "frame_fields": ["登记"]
}
```

- 省略两个字段列表时，自动取整批图共有的常用图号、名称、材料、单位名称和登记字段。指定时用模板的**原始字段名**，合计 1–16 列。同名重复、找不到或受保护的字段不接受指定；不同模板可分组导出。用 `files: ["子目录/图纸.exb"]` 限定文件，包含子目录时导出和导入都传 `recursive=true`。
- 仅限单图页、已保存的 EXB，最多 128 张、总计 256 MiB。默认 `source="offline"`，无需启动图板；`partial_offline_reads` 列出离线解析不完整的文件。遇到新格式、缓存与原生文字不一致时，改用 `source="native_file"` 重新导出。两种模式都使用[本机工作簿组件](#导出明细表到-excel)，不需要启动 Microsoft Excel。

**2. 编辑。** 只在「图纸填写」的黄色区域填单行文本，保留 `0001` 这样的前导零。可以整行排序，不要单独排序某一列。不要改「图纸文件」「图页」、列名或「导出底稿」，不要增删行。不要把已填字段清空，也不要填公式、数值或日期类型；如需日期，请按文本填入。保存为 `.xlsx`（不超过 8 MiB）。

**3. 预览。** 调用 `caxa_import_titleblocks_excel`，指定原图目录、编辑后的表和一个在原图目录外、尚不存在的输出目录：

```json
{
  "folder_path": "<WORKSPACE_ROOT>/待填写",
  "workbook_path": "<WORKSPACE_ROOT>/标题栏与图框.xlsx",
  "output_folder": "<WORKSPACE_ROOT>/回写副本",
  "naming": "number_name"
}
```

- `no_changes` 表示没有差异，不调用图板、不建输出目录。有改动则需 CAXA 2027 和 CRX 0.7，按相对文件名匹配，并核对原图版本、图页及改动字段的原生旧值。底稿校验用于发现误改，不代替人工确认。
- `preview` 只列发生变化的文件。先核对 `drawings[].changes`、`output_name` 和 `unchanged_count`。确认后用原参数加 `preview_id` 再调用。改过或重新保存了工作簿、源图或更换输出位置后请重新预览；源图或底稿已失效时重新导出。
- **仅为改动的图纸生成新 EXB**。命名方式、冲突处理、重开核验和整批发布规则见[批量填写和按图号另存](#批量填写和按图号另存)。只接受 `batch_verified` 且 `published=true` 作为回写成功，不把明细表导出文件当作填写表。

## 图纸复核和定位（服务 1.0）

先请 Agent “检查本次连接的版本、目录和可执行操作，不启动图板”。`caxa_status` 和 `--check` 共用检测，`service` 标明服务、运行环境和包内清单是否一致，`crx` 单独显示连接。`actions` 是环境条件，不是图纸验收。Excel 检查组件路径，未试写。信息处理组件注册不代表许可或能打开文件，未接入编辑。

| 任务 | 用法和边界 |
| --- | --- |
| 找到图页 | `caxa_list_exb_pages(file_path)` 返回页名、ID、比例、直接图元数量及 `file_revision`。后续页带同一版本。多页按唯一 `space_name` 选择，不改变原生编辑的单页限制。 |
| 查看选中圆 | `caxa_inspect_exb` 取 `circles.items[].entity_id` 和 `revision`，把后者作为 `file_revision`，前者作为 `highlight_ids` 传给 `caxa_preview_exb`。最多 16 个圆。直接返回 PNG，显示本页直接直线、圆弧、圆的 XY 投影。不是完整图板渲染，不混用 CRX 的 `index`。 |
| 校对标注和序号 | `caxa_review_exb(file_path, space_name, diameter=118)` 可找旧直径标注及同值圆；省略直径则列出所有识别到的直径文字。`serial_review` 检查显示序号缺失、重复和未定位情况。数量相同不证明关联正确。原生 `include_links=true` 时另有 `link_review`，列出引线命中次数不等于 1 的行。改径预览附 `dimension_review`，不会改标注。 |
| 比较新旧版本 | `caxa_compare_exb(before_path, after_path)` 对比同页标题栏、图框字段、明细、序号显示和直接圆。`source="native_file"` 用 CRX 0.9 读取已保存的单页文件并核对框线。两侧同一来源，不自动降级。按同层、同圆心分组列出减少和增加的直径，不强配同心圆。歧义见 `unresolved`。后续页带 `revision`。无差异不等于两张图完全相同。 |

离线结果基于可读的图纸数据与显示缓存，检查 `reader_complete` 和诊断。当前格式解析不到页时，用原生读取；不能据此判定图中没有对象。

### 技术要求提取与定位

示例：“在这套 EXB 中找包含‘毛刺’的技术要求，列出原文、所在文件、图层和插入位置。”

`caxa_read_technical_requirements(path, contains="毛刺")` 接受单个已保存 EXB 或工程目录的绝对路径，默认不递归。多页文件单独指定 `space_name`；目录内无法读取的文件逐一列出。只读已放到目标图页且离线场景判为可见的 `Text`，不把未插入图块里的旧文字算进去。`inline_requirements` 是标题与正文同一对象，`heading` 是单独的标题；同一匿名图块实例仅有标题和另一条可见文字时，后者标为 `block_body_candidate`，不是已证实的原生关联。`include_other_text=true` 可查普通文字，不读取属性和尺寸文字。

`raw_text` 保留原始标记，`text` 按段落换行。结合文件版本、图页、`insert_path` 与 `entity_id` 定位，`position` 为图页坐标下的插入点，不是包围框。`requirements_partial` 表示读取不全，不可据零命中断言图中没有要求。翻页传原参数、`revision` 和 `texts.next_offset`。不自动改写技术要求。

### 工程增量扫描

`caxa_check_drawing_set` 和 `caxa_analyze_assembly` 每次重新列出目录、读取 EXB 并校验内容。离线模式在同一个服务进程中按内容复用单页解析，`offline_cache.parsed` 是本次尝试解析数，`reused` 是复用数。改名后按新路径重新匹配，增删图纸会重算引用；改动过的工程不能沿用原翻页版本。缓存不落盘，不含 EXB 原文件；限 256 份、每份序列化字段不超过 128 KiB，失败不缓存。`native_file` 始终实时读取，Excel 发布前仍重新核对原图。

### 工程版本比较

示例：“对比旧版和新版工程目录，列出改名、材料和明细用量变化，沿两版明细表找出受影响的上级装配，另存一份变更报告。”

`caxa_compare_drawing_sets(before_folder, after_folder, recursive=false, source="offline", output_path=新报告路径)` 只按唯一标题栏图号匹配；可选 `native_file`，不混用两种来源。每边沿用目录检查上限。`changes` 列图纸增删、改名或移动、标题栏、图框、比例和明细变化。明细按原样序号（含 `$`）对比，`changed_columns` 标注变化列；`other_bytes_changed` 只说明文件不同，不推断改了哪个图元。不会把改了图号的文件自动认定为改名。

`impacts` 区分旧版、新版，每条从受影响的上级装配走到变更图，`links` 依次给出从 0 开始的明细表索引和从 1 开始的行号。每版最多 32 级和 8192 次引用。仅文件名匹配、重号、无法确定的明细和循环列入 `issues`，不视为确定引用；`comparison_partial` 不代表覆盖完整。三张清单按各自 `next_offset` 配合首次 `revision` 翻页。可选 Excel 只在首页指定新的 `.xlsx`，整份报告含范围、变更、影响路径及待核对项，不会覆盖文件。

### 多级装配用量与零件反查

示例：“以 HM-00 为根图号，计算两台电机可确认的零件用量，反查 HM-00-02-0201 装在哪里，列出不能计入的分支。”

`caxa_analyze_assembly(folder_path, root_number, machines=2, where_used="HM-00-02-0201")` 只读目录中已保存的 EXB，默认本层、离线，可选 `recursive=true` 或 `source="native_file"`。根图按标题栏图号唯一匹配，不按文件名猜。`known_leaf_totals` 按代号、单位、类别、名称、材料和配套文件分别汇总，不把中间组件重复计入零件。`references` 返回所选根图下该代号出现的路径和原行；路径中断处不推断下级。`issues` 中 `excluded=true` 的分支不计入小计，名称或材料差异单列。`assembly_partial` 表示仅部分可读或仍有待核项，不能当采购清单。未写单位不推定具体单位，不转换单位。

沿用目录限制；最多 32 级、8192 次明细展开。三类结果分别分页，后续请求按各自 `next_offset` 和最初的 `revision`，保持其他输入不变。不会修改图纸或切换窗口。首页可选 `output_path` 指向新的 `.xlsx` 文件，导出完整的统计范围、已知末级用量、待核对和可选的反查路径。工作簿不受当前页大小限制，超过 Excel 精度的用量按原文保存。翻页省略输出路径。

## Windows x64 便携包

**候选升级包**：[GitHub 预发布 v1.7.0.dev0](https://github.com/Kenrohoro-hub/caxa-mcp/releases/tag/v1.7.0.dev0) 提供 Windows x64 ZIP 和同名 `.sha256`。候选服务配套 CRX 1.5，保留 64 个工具；已实际解包验收。A3/A4 整图打印与增量续跑未通过本轮实机验收，不建议用它替换生产打印环境。详见 [CRX 候选验收记录](native/README.md)。

**上一版升级包**：[GitHub Release v1.6.0.dev0](https://github.com/Kenrohoro-hub/caxa-mcp/releases/tag/v1.6.0.dev0) 中的 `CAXA-MCP-Portable-Windows-x64-v1.6.0.dev0-CRX1.4-697c20a.zip`（CRX 1.4、64 个工具）及其校验文件仍可下载，不覆盖。

完整解压到独立新目录，保留旧目录。运行新版 `run-app.cmd`，用输出替换原 `caxa` 启动项，保留本机自定义的图板路径并重连。保存手头图纸后，在 CAXA 2027 x64 模块管理器中卸载旧模块，加载新目录的 `crx/CaxaNativeControl.crx`。运行新版 `check-env.cmd`，核对服务版本、插件版本、`manifest_consistent=true` 和 `actions` 中的 `edit_bom_code`、`clear_fields`、`clear_bom`；不能只看工具总数。需要回退时恢复原启动项并重新加载旧目录的插件。

旧版 `dist/CAXA-MCP-Portable-Windows-x64-v1.0.0-CRX0.9-694ea51.zip`（服务 1.0.0、43 个工具）及 `.sha256` 保留。

开发前便携快照 `dist/CAXA-MCP-Portable-Windows-x64-CRX0.9-46f735f.zip` 含服务 0.3.0、38 个工具和 CRX 0.9，附 `.sha256`。CRX 0.5 历史包仅有 22 个工具。Excel 需目标机另有工作簿运行环境。

在其他电脑上使用时，优先用便携 ZIP：[解压和接入说明](packaging/README.md)。包内带 Python、所需依赖及编译好的 CRX。离线 DXF 和 EXB 查询不依赖图板；CRX 需要在目标机安装并运行 CAXA 2027 x64。

1.0.0 包在独立中文路径解压后通过 MCP 启动、DXF 出图与改孔、EXB 读取与复核、双图比较、定位图、多级装配和 Excel 导出。未在第二台电脑安装，也未用该便携包验收图板内原生编辑。

要重新打包，在已准备 `.venv`（含 `.[exb]` 所需依赖）且装有 `uv`、PowerShell 7 的构建机上，先用[原生构建说明](native/README.md#构建)编出当前提交的 `CaxaNativeControl.crx`，再执行：

```powershell
New-Item -ItemType Directory -Path dist -Force
./packaging/build-portable.ps1 -OutputPath dist/CAXA-MCP-Portable-Windows-x64.zip
```

构建脚本将官方嵌入式 Python、当前环境对应的 PyPI wheel、已提交的服务源码和 CRX 组装到新 ZIP；不会安装到构建机或改 Agent 配置。目标机不需要打包工具。

## 安装一次 供多个 Agent 使用

在 Windows 上运行，需要 Python 3.10+ 和项目依赖，客户端须支持本地 MCP stdio。离线工具不需要安装或启动 CAXA；打开图纸和截图需要 CAXA 及可操作的桌面窗口。下列命令安装源码服务版本；需要官方 CRX 和内置 Python 的 Windows x64 便携版，请优先使用上面的 GitHub Release。

```powershell
uv tool install 'git+https://github.com/Kenrohoro-hub/caxa-mcp.git@v1.6.0.dev0'
$CaxaMcp = Join-Path (uv tool dir --bin) 'caxa-mcp.exe'
& $CaxaMcp --version
& $CaxaMcp --check
```

本地开发版优先使用标准目录下的 CAXA 电子图板 2027，也支持从安装信息定位。若同机装有多个版本，给 MCP 的 `CAXA_PATH` 填入 2027 的 `Bin/CDRAFT_M.exe` 绝对路径；不会把其他版本的同名进程当成目标。

本地开发可在仓库内运行 `python -m pip install -e .`。运行需要渲染图纸的示例时安装 `python -m pip install -e ".[examples]"`。

## 接入客户端

已安装的发行版可用 `caxa-mcp.exe`。本地开发版应使用项目源码入口，避免启动虚拟环境里旧的同名发行版。在项目根目录运行：

```powershell
& .\.venv\Scripts\python.exe .\server.py --check
& .\.venv\Scripts\python.exe .\server.py --config codex
```

生成的本地配置包含 Python、项目 `server.py` 与找到的图板路径，可从其他工作目录启动。其他客户端替换 `--config` 后的名称。

| 客户端 | 生成配置 | 应用方式 |
| :--- | :--- | :--- |
| [Codex](https://developers.openai.com/codex/mcp) | `& $CaxaMcp --config codex` | 合并到 `~/.codex/config.toml` 的用户配置，也可用下面的 CLI 命令 |
| [VS Code](https://code.visualstudio.com/docs/agent-customization/mcp-servers) | `& $CaxaMcp --config vscode` | 用 `MCP: Open User Configuration` 打开用户级 `mcp.json` 并合并 `servers.caxa` |
| [Claude Code](https://code.claude.com/docs/en/mcp)、Claude Desktop、[Cursor](https://cursor.com/docs/mcp)、Antigravity 及同类客户端 | `& $CaxaMcp --config generic` | 合并 `mcpServers.caxa` 到客户端的用户配置。Claude Code 也可以用下面的 CLI 命令 |
| [OpenCode](https://opencode.ai/docs/mcp-servers/) | `& $CaxaMcp --config opencode` | 合并输出到支持 `mcp.servers` 的用户配置 |

```powershell
codex mcp add caxa -- "$CaxaMcp"
claude mcp add --transport stdio --scope user caxa -- "$CaxaMcp"
```

更新配置后重新连接 MCP；仍显示旧版路径时，先重启客户端再调用 `caxa_status`。如果 2027 首次启动弹出“新建”模板选择，先在图板中取消或完成选择，工具不会替你处理弹窗。

**2027 桌面验证：**用新 MCP 连接启动图板，生成带圆的临时 DXF，在真实 2027 窗口打开并截图。这不等于 CRX 已加载，也不等于任意已有图纸已验证。

各客户端有独立的绘图会话和临时 DXF，窗口操作会在同一个 Windows 会话内依次执行。CAXA 窗口和当前查看的图纸由各客户端共用。仅支持远程 MCP 地址的客户端无法直接启动 Windows 本机的 stdio 服务。

---

## 🛠️ MCP 工具清单 (Tools Reference)

| 工具名 | 说明 | 核心参数 |
| :--- | :--- | :--- |
| `caxa_status` | 检查本机 CAXA 安装、窗口及 CRX 连接状态 | 无 |
| `caxa_launch` | 启动配置的 CAXA 电子图板，或激活它的窗口 | 无 |
| `caxa_create_drawing` | 新建一张带有 GB 标准图框与标题栏的全新图纸 | `paper_size` (A0~A4), `title`, `part_no`, `material`, `scale_text` |
| `caxa_draw_primitives` | 批量绘制几何图元（直线、圆、圆弧、矩形、多段线、文字等） | `primitives` (图元列表), `auto_save` |
| `caxa_draw_dimension` | 绘制标准机械尺寸标注（线性尺寸、直径尺寸、半径尺寸） | `dim_type` (HORIZONTAL/VERTICAL/ALIGNED/DIAMETER/RADIUS), `points` |
| `caxa_draw_parametric_part` | 参数化快速绘制标准机械零件 | `part_type` (stepped_shaft / flange / plate), `params` |
| `caxa_open_drawing` | EXB 默认由 CRX 打开并核对路径；DXF、DWG、生成预览仍用窗口路线 | `file_path`；`zoom_extents` 仅在窗口路线生效；`use_window=true` 可明确为 EXB 选择窗口路线 |
| `caxa_send_command` | 向 CAXA 窗口发送 CAD 命令快捷键或执行宏 | `command_string`, `press_enter` |
| `caxa_capture_screen` | 原分辨率截图保存到本地，返回文件路径 | `output_path` |
| `caxa_capture_view` | 将 CAXA 窗口原分辨率 PNG 直接返回给 MCP 客户端 | 无 |
| `caxa_export_drawing` | 保存 MCP 会话内生成的 DXF；不读取 CAXA 当前窗口 | `output_path` |
| `caxa_generate_flange_dxf` | 离线生成 A3、1:1、四孔法兰 DXF，读回核对图框、标题栏和尺寸 | `output_path`、`part_no`、`material`；可选尺寸、标题 |
| `caxa_inspect_dxf` | 只读查询模型空间的平面圆和文字、尺寸；返回匹配总数和本页数量 | `file_path`、`window`、`diameter`、`layer`、`text_contains`、`offset`、`limit` |
| `caxa_preview_hole_resize` | 定位一个四孔均布组，列出候选和可能仍在引用旧孔径的标注；不写文件 | `file_path`、`window`、`old_diameter`、`new_diameter`；可选 `pattern_center`、`pcd`、`layer` |
| `caxa_apply_hole_resize` | 按预览另存新的 DXF，读回核对孔径、孔心和其他圆 | `preview_id`、`output_path` |
| `caxa_inspect_drawing_info` | 分开读取标题栏、图框、图页、序号和明细表目录 | `file_path`、`space_name`、`source` |
| `caxa_read_bom` | 读取明细表、按材料汇总数量、列出重复序号 | `file_path`、`source`、`table_index`、`offset`、`limit`、`revision` |
| `caxa_update_bom` | 预览修改明细、改图号或清空文本格，另存并核对整表 | `file_path`、`output_path`、`space_name`、`file_revision`、`edits`、`allow_code_change`、`preview_id` |
| `caxa_export_bom_edit_excel` | 导出可回写明细和零件图核对结果 | `folder_path`、`output_path`、`files`、`recursive` |
| `caxa_import_bom_excel` | 预览差异、核算总重、按图号联动标题栏，确认后发布新副本和报告 | `folder_path`、`workbook_path`、`output_folder`、`files`、`recursive`、`sync_titles`、`preview_id` |
| `caxa_export_bom_excel` | 将已保存的 EXB 明细表及材料、采购分类导出为新 Excel | `file_path`、`output_path`、`space_name`、`source`、`table_index`、`revision` |
| `caxa_scan_titleblock_templates` | 按标题栏与图框字段分组、比对参照图、为各组准备导表参数 | `folder_path`、`reference_file`、`aliases`、`files`、`recursive`、`source`、`output_path`、`offset`、`limit`、`revision` |
| `caxa_export_titleblocks_excel` | 从已保存的 EXB 导出可编辑标题栏和图框表 | `folder_path`、`output_path`、`title_fields`、`frame_fields`、`files`、`recursive`、`source`、`expected_template_id` |
| `caxa_import_titleblocks_excel` | 按原图核对表格差异，确认后只另存有变化的 EXB | `folder_path`、`workbook_path`、`output_folder`、`naming`、`recursive`、`preview_id` |
| `caxa_batch_print_pdf` | [整图打印、按幅面归档和合订](#exb-批量打印-pdf) | `folder_path`、`output_folder`、`group_by_paper`、`recursive`、`files`、`paper_sizes`、`book_by_paper`、`book_name`、`preview_id` |
| `caxa_publish_plot_set` | 增量打印、缺页补打、按幅面分册和总册，发布到新目录 | `folder_path`、`output_folder`、`previous_folder`、`files`、`order`、`book_by_paper`、`book_name`、`preview_id` |
| `caxa_review_pdf` | 离线审查 PDF 页面、非空白、裁边和红绿叠图 | `file_path`、`compare_path`、`pages`、`ignore_regions`、`output_folder` |
| `caxa_inspect_papers` | 读取已保存 EXB 的图页、图幅和横竖方向 | `file_path`、`file_revision`、`space_name` |
| `caxa_search_projects` | 按标题栏、图号、图名或文件名搜索工程图 | `folders`、`query`、`recursive`、`source` |
| `caxa_apply_title_template` | 在单张 EXB 副本上新增或换 `.chd` 标题栏，核对旧值和可读版式 | `file_path`、`output_path`、`template_path`、`space_name`、`file_revision`、`field_map`、`expected_defaults`、`preview_id` |
| `caxa_replace_notes` | 预览并批量替换技术要求或普通文字 | `folder_path`、`output_folder`、`old_text`、`new_text`、`files`、`window`、`preview_id` |
| `caxa_audit_project` | 只读工程审图和规则阻断检查 | `folder_path`、`rules_path`、`recursive`、`source` |
| `caxa_compare_usage` | 比较两版工程的用量和明细差异 | `before_folder`、`after_folder`、`root_number`、`machines`、`source` |
| `caxa_check_profile` / `caxa_transform_profile` | 检查或预览变换原生二维轮廓 | 检查：`file_path`、`file_revision`、`tolerance`；变换另用 `output_path`、`indices`、`operation`、`origin`、`value`、`preview_id` |
| `caxa_prepare_delivery` | [整套交付与轮廓合订](#整套交付与轮廓合订)：按规则整理 EXB、目录和清单，系列轮廓可选 DXF、PDF 与书签合订本 | `folder_path`、`output_folder`、`source`、`required_fields`、`expected_title_fields`、`expected_frame_fields`、`block_issues`、`profile_formats`、`preview_id` |
| `caxa_renumber_drawing_set` | [整套联动改图号](#整套图号联动修改)，含图框、装配明细编号、目录和可选整图 PDF | `folder_path`、`output_folder`、`number_map` 或 `old_prefix` + `new_prefix`、`recursive`、`naming`、`include_catalog`、`include_pdf`、`preview_id` |
| `caxa_check_drawing_set` | 按标题栏、图框和明细核对一组已保存的 EXB，按需另存 Excel | `folder_path`、`expected_title_fields`、`expected_frame_fields`、`recursive`、`output_path`、`source`、`offset`、`limit`、`revision` |
| `caxa_batch_update_titleblocks` | 逐图填写或清空标题栏、图框和明细，核对后整批另存 | `folder_path`、`output_folder`、`files`（可含 `bom`）、`title_fields`、`frame_fields`、`clear_title_fields`、`clear_frame_fields`、`naming`、`recursive`、`source`、`preview_id` |
| `caxa_batch_convert_exb_version` | 通过官方 CRX 批量另存 EXB 到指定支持版本 | `folder_path`、`output_folder`、`target_version`、`files`、`recursive`、`preview_id` |
| `caxa_update_titleblock` | 预览并核验填写后的新 EXB | `file_path`、`space_name`、`output_path`、`title_fields`、`frame_fields`、`clear_title_fields`、`clear_frame_fields`、`preview_id` |
| `caxa_inspect_native_design` | 读取磁盘 EXB 的直接圆、图框线范围、数据行及可选序号关联 | `file_path`、`include_links`、`file_revision`、`offset`、`limit` |
| `caxa_edit_bom_rows` | 单页二维表增行、排序、删除无引线行 | [通用参数](#原生明细行图框模板与圆径)、`action`、`insert_at`、`values`、`serial_order`、`delete_serial`、`plain_2d` |
| `caxa_replace_frame_template` | 试装同幅面模板并另存 | [通用参数](#原生明细行图框模板与圆径)、`template_path` |
| `caxa_resize_native_circles` | 直接修改独立圆直径并另存 | [通用参数](#原生明细行图框模板与圆径)、`edits` |
| `caxa_inspect_exb` | 离线读取 EXB 的独立圆 | `file_path`；可选 `space_id`、`window`、`diameter`、`layer`、`offset`、`limit` |
| `caxa_prepare_exb_hole_resize` | 准备改径工作副本；可用 CRX 打开副本，不编辑图元 | `file_path`、`output_path`、`source_revision`、`centers`、`old_diameter`、`new_diameter`；可选 `open_in_caxa` |
| `caxa_save_exb_working_copy` | 确认活动图为工作副本后请求窗口保存；不代表保存成功 | `edit_id` |
| `caxa_verify_exb_hole_resize` | 读回核验并发布成品；可用 CRX 打开成品，单独报告结果 | `edit_id`；可选 `reopen_in_caxa` |
| `caxa_native_status` | 检查 CRX 版本、能力，或查询已有操作回执 | 可选 `request_id` |
| `caxa_native_query` | 读取当前页独立圆；可用完整路径及页名核对结果 | 可选 `expected_path`、`expected_space`、`request_id` |
| `caxa_native_verify_circles` | 用 EXB 文件的指定图纸空间逐圆核对 CAXA 中的活动页 | `file_path`、`space_id` |

CAXA 窗口操作需要已登录且未锁屏的 Windows 桌面。若 CAXA 弹出字体替换等对话框，先在 CAXA 中处理，再重试工具。打开失败时查看返回的 `error`。

连续绘图时可以把图元和尺寸工具的 `auto_save_and_open` 设为 `false`，完成后调用一次 `caxa_open_drawing` 预览。生成工具返回的 `file_path` 或 `saved_path` 指向实际保存的 DXF。默认生成路径和预览副本都是会话临时文件，需要保留时用 `caxa_export_drawing` 导出到自己的目录，或在新建图纸时指定 `save_path`。

---

## 本地开发版连接

用下列字段直接连接当前源码，避免误接到已安装的旧版。将 `<PROJECT_ROOT>` 换成项目根目录的绝对路径。改用已装项目依赖的 Python 也可以。客户端重新连接后用 `caxa_status` 核对服务版本、目录和实际工具总数；不必为 CRX 另配一个 MCP 服务。

- `command`：`<PROJECT_ROOT>/.venv/Scripts/python.exe`
- `args`：`["<PROJECT_ROOT>/server.py"]`

[CRX 加载、打开 EXB 与读图验收](native/README.md)。图板须在本机运行并加载新模块；插件未连接、宿主不唯一或打开结果不明时，不自动改用窗口路线。

## 离线 DXF 快速上手（本地开发版）

1. 用 `caxa_generate_flange_dxf` 指定一个尚不存在的 `.dxf` 路径（目录须已存在）及图号、材料。默认外径 160、内径 50、厚度 20、分度圆 Ø120、四孔 Ø10，单位为毫米。模板放不下会拒绝输出，不自动改变比例或零件尺寸。
2. 用 `caxa_inspect_dxf` 查源图。`window` 是 `[[左, 下], [右, 上]]`，按圆心筛选；文字在模型空间单独搜索。`match_count` 是筛选后的总数，`returned_count` 是本页数量，可用 `next_offset` 继续读。未声明为毫米的图纸可查图，但不会假定单位来改孔。
3. 用 `caxa_preview_hole_resize` 预览，例如把默认法兰的四孔从 Ø10 改为 Ø12：区域 `[[240,90],[390,235]]`，组中心 `[315,163]`，分度圆直径 `120`。有多个可能的孔组时，缩小范围，或同时提供组中心和分度圆直径；数量不符、孔不是均布或图层锁定时不会发出预览号。
4. 同一次连接内，把成功返回的 `preview_id` 交给 `caxa_apply_hole_resize`，指定另一个新 `.dxf` 路径。源图变了要重新预览；同一个连接只保留最近一次预览，提交成功后不能重复提交。如果没收到结果，先查目标文件，不要直接重发。

`geometry_verified` 只表示已从副本读回并核对圆图元。首版只改明确以毫米为单位、位于模型空间的二维独立圆；**不自动改旧标注、剖视或块内图元**。结果会列出可能仍在引用旧孔径的标注，即使列表为空也要复核关联视图。如需看外观，再用 CAXA 打开副本。旧 EXB 可以在 CAXA 手动另存为 DXF 副本再尝试，转换保真没有验证。

## 原生 EXB 改孔径（本地开发版）

先用[本地开发版连接](#本地开发版连接)。在项目环境安装 `ezexb` 扩展依赖：

```powershell
uv pip install --python .\.venv\Scripts\python.exe -e '.[exb]'
```

**下表是旧版手动工作副本流程。** 如需 Agent 直接改圆，请用 [CRX 0.9 原生改径](#原生明细行图框模板与圆径)。下表的离线读取与磁盘核验不需要打开 CAXA，手动改径和保存需要可操作的 CAXA 桌面。建议先用一张测试图：一组四个 Ø10 的独立圆、一个同为 Ø10 的干扰圆，再放一条写着 `4×Ø10` 的文字。各数值按图纸自身单位解释，不自动认定为毫米。

| 步骤 | 操作 |
| --- | --- |
| 1. 查图 | `caxa_inspect_exb` 查询指定图纸空间（`space_id`）的独立圆，按直径、图层或区域缩小候选。记录 `revision` 和四个目标的 `[x,y]`。`circle_edit_coverage=false` 时不要改；仅标注语义尚未解释的情况会单独列诊断。 |
| 2. 准备副本 | `caxa_prepare_exb_hole_resize` 传入 `source_revision`、`centers`、`old_diameter=10`、`new_diameter=12` 和新的 `output_path`。有同位圆、源图变更或目标不唯一时会停止。`open_in_caxa=true` 通过 CRX 打开 `working_path`；打开结果另列，不影响副本。 |
| 3. 在 CAXA 编辑并保存 | 只在返回的工作副本、指定图纸空间改圆，逐一核对选中的圆心与原半径，修改已有圆的半径（Ø12 对应 R6），不要删圆重画。无法确认对象则停。退出正在编辑的对话框，调用 `caxa_save_exb_working_copy` 或在该副本中使用 CAXA 的保存功能。`save_requested` 只表示发送了保存操作。 |
| 4. 核验与重开 | `caxa_verify_exb_hole_resize` 传同一连接的 `edit_id`，可选 `reopen_in_caxa=true`。只有磁盘读回通过才会写到原先约定的 `output_path`；如果 CRX 打开失败，已核验的成品保留，打开失败单独报告。还要在 CAXA 里量径并复核标注与关联视图。 |

- `circles_verified` 表示从副本读回核对了目标圆、其他存储圆及结果列出的基本几何类型，不表示标注、块实例、样式、剖视等都已核对。`possible_old_diameter_annotations` 是对部分旧孔径文字的提示，结果为空也不能跳过复核。程序不会自动替你改标注。
- 如果 CAXA 保存成 `ezexb` 不支持的图纸版本，保留工作副本并在 CAXA 中选择能读取的 **原生 EXB** 版本另存，仍用该工作副本路径核验。不要把试验文件覆盖到源图。没有通过核验不会产生最终交付文件；可先检查或保留 `working_path` 中的手动结果。每个 MCP 连接只保留最近一次计划。关闭工作副本后，可清理其所在的独立 `caxa-exb-*` 文件夹。
- 可复现的桌面验收图：CAXA 2027 自带的 `Samples/Mng/Pic8.exb`。只读核对确认该样图在 `Paper1`（`space_id=-7`）的 `0层` 中，区域 `[[-300,110],[-75,215]]` 恰有四个 Ø10 目标圆，区域 `[[-300,-155],[-75,-60]]` 恰有四个 Ø10 干扰圆。先用 `caxa_inspect_exb` 核对数量和最新版 `revision`，只修改前一区域的四个圆；用 CAXA 原生保存并重开后，分别确认四个 Ø12 和四个 Ø10。样图仅用作原件，不要直接打开它来编辑。
- 此样图的两组圆已从磁盘读取核对；**在 2027 界面选孔、原生保存并重开尚未验收**。常用的桌面 DXF 验证和 CRX 试验均不能替代这项验证。

## 💡 使用示例 (Examples)

### 示例 1：绘制多级传动阶梯轴
运行示例脚本：
```bash
python examples/02_draw_stepped_shaft.py
```
该脚本将绘制包含调质热处理要求、4段阶梯、倒角与全套直径/长度尺寸的传动轴，并在 CAXA CAD 中全屏展示。

### 示例 2：绘制管路法兰盘
运行示例脚本：
```bash
python examples/03_draw_flange.py
```
自动生成外径 165mm、内孔 50mm、PCD 125mm 均布 4×Φ18 螺栓孔的法兰盘正投影与剖面侧视图。

### 示例 3：电气工程零部件——图块与复用训练 (A3全图)
运行示例脚本：
```bash
python examples/04_exp2_electrical_parts.py
```
一键生成标准 A3 横向图幅下的 4 个电气设备机加工零件（电机转轴、端盖法兰盘、接线盒安装板、电机散热风扇轮毂），自动封装 `TITLE_BLOCK_A3` 参数化属性标题栏、`MOTOR_END_COVER` 与 `TERMINAL_PLATE` 具名工程图块，并导出独立图块库与 4K 超清光栅预览。

### 示例 4：自然语言直接驱动
在支持 MCP 的 AI 聊天窗口中直接输入：
> *“帮我在 CAXA 里绘制一个法兰盘：外径 120mm，内径 40mm，厚度 15mm，在 85mm 分度圆上均布 4 个 12mm 螺栓孔，带尺寸标注，使用 A3 国标图纸。”*

AI 将自动调用 `caxa_draw_parametric_part` 工具，2 秒内即可在您的 CAXA 屏幕上完成出图！

---

## 🧪 自动化测试 (Tests)

在项目根目录运行自动测试（不打开 CAXA）：

```powershell
python -m unittest discover -s tests -v
```

测试通过真实 MCP 连接生成、查询和修改临时 DXF；EXB 测试覆盖同位干扰圆、支持范围、误保存、读回时源图变更、结果不覆盖及窗口回执与磁盘核验分离。自动化测试不代替图板实测，参见[原生验收记录](native/README.md#当前进度与验收)。

---

## 🤝 参与贡献 (Contributing)

欢迎提交 Issue 和 Pull Request！
- 欢迎扩展更多国标标准件库（齿轮、轴承、弹簧、花键、箱体等）；
- 欢迎贡献 CAXA 3D (实体设计) 联动接口；
- 欢迎适配更多 CAXA 历史版本或 AutoCAD / 浩辰 CAD / 中望 CAD 跨平台扩展。

---

## 📄 许可证 (License)

本项目采用 [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE) 发布。它保留 MIT 风格的使用、修改和再分发授权，但额外排除许可证中定义的 Anthropic/Claude 相关主体；这不是 OSI 标准 MIT License。
Copyright (c) 2026 [phosugar](https://github.com/phosugar).
