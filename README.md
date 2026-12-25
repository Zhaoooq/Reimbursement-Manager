<div align="center">
  <img src="docs/assets/app-icon.png" alt="豹销 BaoGo" width="96" />

  <h1>豹销 BaoGo v0.3.1</h1>

  <p><strong>在一个窗口里找出缺少的材料、核对原件、导出报销包。</strong></p>
  <p>Windows 10 / 11 · 64 位便携版 · 本地 SQLite · 无需注册</p>

  <p>
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/releases/download/v0.3.1/ReimbursementManager-0.3.1-win64.zip"><strong>下载 v0.3.1 正式版 ZIP（54.7 MB）</strong></a> ·
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/releases/download/v0.3.1/ReimbursementManager-0.3.1-win64.zip.sha256">SHA-256 校验文件</a> ·
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/releases/tag/v0.3.1">发布说明</a>
  </p>
  <p>
    <a href="#安装与升级">安装与升级</a> ·
    <a href="#三栏工作台">三栏工作台</a> ·
    <a href="#数据与备份">数据与备份</a> ·
    <a href="#本地开发">本地开发</a> ·
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/issues">反馈问题</a>
  </p>
</div>

## 安装与升级

**首次使用**　将 ZIP 完整解压到一个较短的新目录，保留 `_internal` 文件夹，双击 **`ReimbursementManager.exe`**。无需安装 Python。再次双击会唤回已打开的窗口。

**从 v0.3.0 或 v0.2.9 升级**

1. 先在旧版「设置」中备份数据库，再单独复制附件归档目录。**数据库备份不含发票、照片和截图。** 如果启动时已弹出更新提醒，可以先选「稍后」完成备份。
2. 联网启动旧版会自动检查更新。手动检查时，v0.3.0 点击右上角齿轮，在「设置与备份 → 关于豹销」中点击「检查更新」。v0.2.9 在「设置 → 应用更新」中检查。看到「新版本 v0.3.1」后点击「立即更新」。
3. 客户端下载并校验安装包，替换程序文件后自动重启。在「设置与备份 → 关于豹销」中确认版本为 v0.3.1。原位升级保留原目录名，继续使用原有批次、物品、凭证、附件和配置。

v0.2.8 也可在设置中检查更新。较早版本的数据库会在启动时自动迁移。若旧物品未匹配到模板，可在编辑区选择「本项模板」并保存。

**手动升级**　若访问 GitHub 超时或 Windows 提示路径过长，请退出旧程序，下载上方正式版 ZIP，完整解压到较短的新目录再启动。程序目录与数据目录相互独立，请勿把票据或备份放进程序目录。

**图标仍显示旧版**　更新后程序会通知 Windows 刷新图标。若桌面快捷方式仍显示旧图，右键打开「属性 → 更改图标 → 浏览」，选择主程序目录下的 `_internal\reimbursement_manager\ui\resources\icons\app.ico` 并应用。保留原来的「目标」。如果任务栏之前固定过旧版，重新打开后仍显示旧图，可手动取消旧固定项，再将更新后的快捷方式固定到任务栏。

<details>
<summary>在 PowerShell 中校验下载的 ZIP</summary>

在 ZIP 所在文件夹打开 PowerShell，运行以下命令。结果应与上方校验文件一致，字母大小写不影响比对。

```powershell
(Get-FileHash -Algorithm SHA256 -LiteralPath ".\ReimbursementManager-0.3.1-win64.zip").Hash
```

v0.3.1 Windows x64 的 SHA-256 为 `85a6cca0461b183184621073a6d2dd203a09da944cdfe4cbecff8decd4d54e2c`。如果不一致，请勿运行该文件，重新从[正式发布页](https://github.com/Zhaoooq/Reimbursement-Manager/releases/tag/v0.3.1)下载。

</details>

## 三栏工作台

| 位置 | 常用操作 |
| --- | --- |
| 左栏 · 批次 | 点击「报销批次」旁的「+」新建批次，或选择「全部物品」查看所有批次。 |
| 中栏 · 物品 | 展开「数据概览」查看金额。切到「待补齐」查看缺项和待拼接的凭证。按 **Ctrl+F** 搜索物品、商家、订单号或批次。 |
| 右栏 · 材料 | 核对单价、数量和模板，拖入材料，点击缩略图放大。通过附件菜单打开原件、定位文件夹或移除附件。 |

### 录入物品和发票

- 在批次中按 **Ctrl+N** 手动建项，连续录入可选「保存并继续」。编辑已有物品时按 **Ctrl+S** 保存。
- **将发票 PDF 拖到中栏**，或点击「+ 发票建项」，可逐张预填新物品。**拖到右栏的发票格**则把文件归入当前物品。程序在本机读取前五页的文本层，请对照原票核对名称、商家、数量和金额。扫描件需手动填写。
- 单价超过 200 元时，软件提醒确认是否需要入库单。可以跟随模板或对单件物品选择「需要」「不需要」。修改价格或模板会保留单独选择。
- 右上角齿轮可调整主题、字号和材料模板。保存模板会同步关联物品的材料清单，移除某类要求后，已归档的附件仍可查看。

### 拼接支付凭证

当订单和支付截图都是必需材料，且各有一张有效 JPG 或 PNG 时，上传后可自动生成支付凭证。

多张截图时，在右栏「支付凭证」旁点击 **「+ 分组」**。合并付款可选「合为一组」，分次付款可选「按顺序配对」或手动添加分组。调整分组和顺序时，拼接预览实时更新。核对左侧订单、右侧支付后生成凭证。原图变更或缺失时，请重新核对。

### 查看批次状态

物品旁的绿勾表示材料齐备。非空批次中所有物品都未提交且全部亮绿勾时，标题显示 **「待提交」**。缺件、待拼图或入库单选择待定时，标题显示「收集中」。数据概览的「未提交」金额包括这两类批次。若在程序外移动了附件，可按 **F5** 重新核对。

实际提交后，点击标题旁的下拉菜单，选择「整批标记已提交」。补齐材料不会自动提交，移除附件也不会撤回已提交或已报销的状态。

### 导出报销材料

- **单件**　在物品的「更多操作」菜单选择「导出本项」。提交材料需齐全。
- **整批**　选中批次后点击「导出」，可生成文件夹或 ZIP。缺材料时可以取消并补齐，也可以「强制导出」有效材料，查看随附的 `导出结果.txt`。
- 导出保留原始归档。只有勾选「导出成功后标为已提交」并通过提交检查，整批物品才会在导出成功后转为已提交。材料齐全与否、报销流程状态分别显示。

## 数据与备份

正式版仍使用 Reimbursement Manager 的数据目录。可在「设置与备份 → 报销附件归档目录」点击「打开目录」查看实际位置。

| 数据 | 正式版默认位置 |
| --- | --- |
| 业务数据库 | `%LOCALAPPDATA%\ReimbursementManager\data\app.db` |
| 报销附件 | `%LOCALAPPDATA%\ReimbursementManager\data\archive\` |
| 外观与配置 | `%LOCALAPPDATA%\ReimbursementManager\config\` |
| 恢复前的安全备份 | `%LOCALAPPDATA%\ReimbursementManager\data\backups\` |

**完整备份**　点击「设置与备份 → 备份数据库」，保存生成的 `.db` 和 `_info.json`。另行复制整个附件归档目录，保留其内部结构。恢复数据库会先校验备份并创建安全副本，再替换当前数据库。附件需单独还原，完成后重启程序。

**独立试用版**　`BaoGo.exe` 使用 `%LOCALAPPDATA%\BaoGo-Trial\ReimbursementManager\`，禁用在线更新。正式版不会自动导入试用记录。需要保留试用材料时，请单独备份试用数据库和附件。详见[试用版说明](docs/baogo-trial.md)。

### 附件如何保存

添加附件时，软件默认复制原件，按批次、物品和材料类型重命名，用 SHA-256 检查同一物品内的重复文件。移除附件时，文件移入归档目录下的 `.trash`。支持 PDF、PNG、JPG/JPEG、WebP、BMP、TIF/TIFF、HEIC/HEIF 归档。

```text
archive/
├─ 2026-08_实验耗材报销/
│  ├─ 001_树莓派Zero2W/
│  │  ├─ 001_树莓派Zero2W_实物照片_01.jpg
│  │  ├─ 001_树莓派Zero2W_支付截图_01.png
│  │  └─ 001_树莓派Zero2W_发票_01.pdf
│  └─ 002_SD卡/
└─ .trash/
```

## 本地开发

### 环境要求

- Python 3.12+
- Windows 10/11

### 安装依赖

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

### 启动应用

```powershell
python -m reimbursement_manager
```

安装开发依赖后，也可直接使用控制台入口命令：

```powershell
reimbursement-manager
```

开发模式的运行数据位于项目内的 `data/` 目录（已被 Git 忽略）：

```text
data/
├─ app.db
├─ archive/
├─ backups/
├─ config/
└─ logs/
```

> 注：开发模式下没有独立的已安装程序目录，“设置”页面会自动隐藏“应用更新”区块。

如需单独运行核心数据层与文件归档演示（隔离写入 `data/phase1-demo/`，支持 `--workspace` 指定目录）：

```powershell
python scripts/demo_phase1.py
```

### 数据库迁移

应用启动时会自动将 SQLite 数据库升级到最新 Alembic 版本。开发时如需手动执行迁移或查看当前版本：

```powershell
alembic upgrade head
alembic current
```

正式数据库 Schema 仅通过 Alembic migration 维护，不依赖 `Base.metadata.create_all()`。

### 测试

```powershell
python -m pytest
```

在无图形环境中运行 PySide6 UI 测试时：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "$env:WINDIR\Fonts"
python -m pytest
```

### UI 诊断日志（可选）

定位窗口或提示气泡问题时，可设置环境变量 `RM_UI_TRACE=1`（或在当前工作目录 / 可执行文件同目录放置空文件 `ui-trace.flag`），事件日志会写入 `%LOCALAPPDATA%\ReimbursementManager\logs\ui-trace.log`。正常运行时该过滤器不会启用。

## 构建与发布

### 构建 Portable 发布版

1. 清除试用构建标记，使用正式入口生成 PyInstaller `onedir` 构建。脚本会清理本次构建的临时目录和对应程序目录。

```powershell
Remove-Item Env:BAOGO_TRIAL_BUILD -ErrorAction SilentlyContinue
python scripts/build_windows.py
```

2. 从 `dist/ReimbursementManager/` 生成版本化 Portable 目录并执行完整性与隐私内容校验：

```powershell
python scripts/create_release.py
```

输出目录格式为：

```text
release/
└─ ReimbursementManager-0.3.1-win64/
```

发布目录内保留运行所需的 Alembic 迁移脚本。正式包不附带本地数据库、日志、备份或报销附件。

发布到 GitHub Releases 时，将版本目录打包为 `ReimbursementManager-<版本>-win64.zip`，并附上同名的 `.zip.sha256` 文件（内容为 ZIP 的 64 位十六进制 SHA-256 值）。客户端默认查询 [GitHub 最新正式版](https://github.com/Zhaoooq/Reimbursement-Manager/releases/latest)。当 API 返回 HTTP 403 或 429 时，客户端尝试从正式发布页获取版本并读取 `.zip.sha256` 校验文件。

### 开发者本机部署

以下命令会替换目标程序目录。请先退出正在运行的正式版，再按需要选择一条命令。

```powershell
python scripts/deploy_local.py               # 构建 → 部署到默认目录 → 重建桌面快捷方式
python scripts/deploy_local.py --skip-build  # 跳过构建，部署现有 dist/ReimbursementManager
python scripts/deploy_local.py --target D:\Apps\ReimbursementManager --no-shortcut
```

也可直接双击 `scripts/deploy_local.cmd`（优先使用 `.venv\Scripts\python.exe`）。默认安装目录为 `%LOCALAPPDATA%\Programs\ReimbursementManager`，并在桌面创建 `报销归档.lnk` 快捷方式；部署过程只替换程序目录，不影响 `%LOCALAPPDATA%\ReimbursementManager` 中的用户数据。

## 项目结构

```text
Reimbursement-Manager/
├─ pyproject.toml                   # 项目元数据、依赖与入口点配置
├─ alembic.ini                      # Alembic 迁移配置
├─ ReimbursementManager.spec        # PyInstaller Windows onedir 打包配置
├─ src/reimbursement_manager/
│  ├─ __main__.py                   # python -m reimbursement_manager 入口
│  ├─ app.py                        # 应用启动、单实例控制与服务装配
│  ├─ updater.py                    # 应用内更新安装器（--apply-update 入口）
│  ├─ version.py                    # 唯一版本号来源（__version__）
│  ├─ config/                       # 开发/打包运行路径、设置与静态资源定位
│  ├─ database/                     # SQLAlchemy 模型、仓储、默认种子与 Alembic 迁移
│  ├─ domain/                       # 领域枚举、金额计算、支付分组模型与状态推导
│  ├─ services/                     # 批次、物品、模板、附件、命名、完整度、拼接、导出、备份恢复与更新服务
│  ├─ ui/                           # PySide6 窗口与对话框、主题令牌、SVG 图标、QSS 样式、单实例与 UI 诊断
│  └─ utils/                        # 轮转日志配置与带重试的目录清理工具
├─ scripts/                         # 构建、发布、本机部署、Phase 1 演示与 UI 评审截图脚本
├─ docs/                            # README 图标资源、架构决策记录（ADR）、设计计划与 UI 评审记录
└─ tests/                           # 配置、数据库、领域、服务、集成与 UI 自动化测试
```

## 技术栈

Python 3.12+、PySide6、SQLite、SQLAlchemy 2.x、Alembic、pytest、PyInstaller。

## 版本控制与隐私

仓库只保存应用代码、测试、迁移、文档和构建配置。`.gitignore` 会排除本地数据库、附件归档、备份、日志、`.trash/`、UI 预览截图、构建产物和虚拟环境，避免将真实报销材料提交到 Git。
