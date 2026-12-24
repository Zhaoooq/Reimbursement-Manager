<div align="center">
  <img src="docs/assets/app-icon.png" alt="豹销 BaoGo" width="96" />

  <h1>豹销 BaoGo · Reimbursement Manager</h1>

  <p><strong>一次归档，理清每一笔报销。</strong></p>

  <p>Windows 本地报销材料管理工具，把批次、物品、发票、订单与支付凭证井井有条地收在一起。</p>

  <p>
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/releases/latest"><img src="https://img.shields.io/github/v/release/Zhaoooq/Reimbursement-Manager?label=%E6%9C%80%E6%96%B0%E7%89%88%E6%9C%AC&color=2563eb" alt="最新版本" /></a>
    <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6" alt="Windows 10 / 11" />
    <img src="https://img.shields.io/badge/%E6%95%B0%E6%8D%AE%E5%AD%98%E5%82%A8-%E6%9C%AC%E5%9C%B0%20SQLite-0f766e" alt="本地 SQLite" />
    <img src="https://img.shields.io/badge/Python-PySide6-41CD52" alt="Python PySide6" />
  </p>

  <p>
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/releases/latest"><strong>下载 Windows 版</strong></a> ·
    <a href="#主要功能">主要功能</a> ·
    <a href="#使用-portable-发布版">使用指南</a> ·
    <a href="#本地开发">本地开发</a> ·
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/releases">更新记录</a> ·
    <a href="https://github.com/Zhaoooq/Reimbursement-Manager/issues">反馈问题</a>
  </p>
</div>

> 本分支准备 v0.3.0。上方下载链接始终指向 GitHub 最新公开版。正式版沿用 `ReimbursementManager.exe` 入口和原有数据目录。

豹销 BaoGo 是一款面向个人日常报销的 Windows 桌面工具。在三栏工作台中，左侧选批次，中间看物品与缺项，右侧核对附件。拖入发票、实物照片或截图后，软件自动重命名并归档。材料收齐后，可以按物品或整批导出。

你可以按报销场景自定义材料模板、对超过 200 元的物品按需设定入库单要求，也能在内置窗口里把多张订单与支付截图配对拼接成规范凭证。应用使用 Python 3.12+ 与 PySide6 构建，所有数据库与附件均保存在本机，无需联网账号，解压即用。

## 主要功能

### 批次与物品管理

- 创建和删除报销批次（为保护已有材料，仅允许删除空批次）；创建、编辑和删除报销物品。
- 新增或编辑物品时填写单价和数量，总金额以整数分精确计算并自动更新；单价超过 200 元时，表单会提醒确认是否需要入库单。
- 入库单默认跟随模板，也可按单个物品选择“需要提交”或“无需提交”，后续修改价格或模板时保留该选择。
- 物品编辑改名或删除时，自动同步归档目录、文件名与批次内连续序号，删除的附件文件会安全移入 `.trash/`。

### 材料模板与自定义类型

- 内置 7 种材料类型（实物照片、支付截图、发票、订单截图、订单详情、入库单、其他）和默认“普通购物”模板，并支持在模板编辑器中新增自定义材料类型。
- 模板保存后会同步更新关联物品的材料清单；移除某项材料类型时，已上传的历史附件仍可在物品详情中查看。

### 附件归档与状态追踪

- 支持点击选择或直接拖入一个或多个附件，默认**复制**到归档目录而不改动原始文件；同一物品内自动通过 SHA-256 校验去重。
- 附件支持 `.pdf`、`.png`、`.jpg`、`.jpeg`、`.webp`、`.bmp`、`.tif`、`.tiff`、`.heic`、`.heif`（文件选择弹窗默认筛选 JPG/PNG/PDF，拖拽支持全部已支持格式）。
- 自动执行 Windows 安全重命名，统一处理非法字符、保留设备名、超长名称与同名冲突。
- 支持直接打开附件、打开附件所在文件夹；删除附件时移入归档目录的 `.trash/` 而不是直接永久删除；外部手动删除或移动文件时标记为“文件缺失”且不崩溃。
- 动态计算收集完整度与提交就绪状态，并将其与报销流程状态（`收集中` / `已提交` / `已报销` / `已归档`）分离管理；支持按单个物品或整批推进至已提交、已报销。

### 支付凭证多图拼接

- 订单与支付截图均为必需且各有一张有效 JPG 或 PNG 时，上传后可自动生成支付凭证。
- 在“支付凭证”旁点击“+ 分组”，可合为一组、按顺序配对或手动添加分组。每组左侧为订单、右侧为支付。调整分组或顺序后，实时预览拼接效果，核对后生成凭证。
- 导出时按组收录有效凭证。原图变更或缺失时，请重新核对拼图。

### 页面视图、搜索与导出

- 启动后进入“全部物品”，可展开数据概览或切换到“待补齐”。按 Ctrl+F 可搜索物品名称、商家、订单号和批次名称。
- 在批次中按 Ctrl+N 新增物品。把发票 PDF 拖到中栏可逐张建项，拖到右侧材料格则添加到当前物品。自动预填仅读取前五页的文本层，请核对金额和商家，扫描件需手工录入。
- 点击右上角齿轮进入“设置与模板”，可调整主题、字号及材料模板。
- 导出不会修改原始归档目录：
  - **单个物品导出**：在物品详情中导出提交材料目录（要求提交材料完整）。
  - **批次导出**：在批次详情中选择导出文件夹或批次 ZIP；材料不完整时会列出缺失明细，可取消或明确选择“强制导出”，强制导出时会附带生成 `导出结果.txt`。

### 备份恢复与应用更新

- 在“设置”页面可备份或恢复 SQLite 数据库；备份会同时生成 `.db` 与 `_info.json` 元信息文件，恢复前会自动校验数据库完整性与 Schema 版本，并先创建安全备份。
- 支持单实例运行，再次启动程序会唤回已打开的窗口。
- Portable 发布版启动后会在后台检查 GitHub Releases 更新，发现新版本时弹出提醒。也可在“设置与备份 → 应用更新”中手动检查。更新会校验 SHA-256 并在重启后替换程序目录，不影响数据库与附件。

## 使用 Portable 发布版

解压发布包后，直接运行目录中的 `ReimbursementManager.exe` 即可启动，无需安装 Python 或开发环境。再次双击会唤回已打开的窗口。

### 运行数据与目录结构

程序目录与用户数据相互独立。Portable 模式下，所有应用数据保存在 `%LOCALAPPDATA%\ReimbursementManager\` 下：

- 数据库：`%LOCALAPPDATA%\ReimbursementManager\data\app.db`
- 报销附件归档目录：`%LOCALAPPDATA%\ReimbursementManager\data\archive\`（可在“设置与备份”中查看路径并打开目录）
- 附件回收目录：`%LOCALAPPDATA%\ReimbursementManager\data\archive\.trash\`
- 日志：`%LOCALAPPDATA%\ReimbursementManager\logs\`
- 配置与备份目录：`%LOCALAPPDATA%\ReimbursementManager\config\`、`%LOCALAPPDATA%\ReimbursementManager\backups\`（恢复数据库前自动生成的安全备份保存在 `data\backups\`）
- 更新暂存目录：`%LOCALAPPDATA%\ReimbursementManager\updates\`（安装完成后下次启动自动清理）

删除或移动 Portable 程序目录不会删除数据库和附件归档；反过来，复制程序目录也不等于备份全部业务数据。

归档目录采用可迁移的相对路径结构（数据库仅记录相对于归档根目录的路径）：

```text
archive/
├─ 2026-08_实验耗材报销/
│  ├─ 001_树莓派Zero2W/
│  │  ├─ 001_树莓派Zero2W_实物照片_01.jpg
│  │  ├─ 001_树莓派Zero2W_支付截图_01.png
│  │  ├─ 001_树莓派Zero2W_支付截图_合并_01.png
│  │  └─ 001_树莓派Zero2W_发票_01.pdf
│  └─ 002_SD卡/
└─ .trash/
```

### 备份与恢复

“设置”页面提供数据库备份与恢复功能。数据库备份**不包含** JPG、PNG、PDF 等实际附件文件；如需完整保留报销资料，请同时备份：

1. 数据库备份文件（`.db` 及同名的 `_info.json`）；
2. 报销附件归档目录（`archive/`）。

恢复数据库会替换当前数据库文件，系统会先对当前数据库执行安全备份，并在需要时自动将旧版本备份迁移到当前 Schema；恢复操作不会复制、修改或删除附件文件，完成后请重新启动应用。

### 版本升级说明

- **从 v0.2.9 或 v0.2.8 升级**，请先备份数据库和附件。v0.3.0 公开发布后，可在旧版“设置 → 应用更新”中检查更新。也可退出旧版后，将 `ReimbursementManager-0.3.0-win64.zip` 完整解压到新目录，保留 `_internal`，运行 `ReimbursementManager.exe`。正式版沿用原有数据库、归档、配置和单实例锁。v0.2.9 无需更改数据库结构，较早版本启动时会执行迁移。
- **独立试用版**使用 `BaoGo.exe`，数据位于 `%LOCALAPPDATA%\BaoGo-Trial\ReimbursementManager\`，不参与正式版升级。正式版不会自动导入试用数据。详见[试用说明和快捷键](docs/baogo-trial.md)。
- **从 v0.2.7 及更早版本升级**，启动时会自动执行数据库迁移，按旧材料清单唯一匹配已有模板。未自动匹配时，可在物品编辑区选择“本项模板”并保存。
- **路径过长时**，请退出旧程序，手动将 ZIP 解压到较短的新目录，例如 `D:\Apps\BaoGo`。Windows 未开启长路径支持时，过深的解压或更新暂存目录可能导致迁移文件无法写入。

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
└─ ReimbursementManager-0.3.0-win64/
```

构建和发布产物不包含用户数据库、日志、备份、源码或报销附件。

发布到 GitHub Releases 时，将版本目录打包为 `ReimbursementManager-<版本>-win64.zip`，并附上同名的 `.zip.sha256` 文件（内容为 ZIP 的 64 位十六进制 SHA-256 值）。当 GitHub API 限流或拒绝访问时，客户端会回退到官方发布页与 `.zip.sha256` 校验文件完成更新。

### 更新本机已安装的版本

如果已在本机使用便携安装目录，构建完成后可直接覆盖部署，无需通过 GitHub 下载：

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
