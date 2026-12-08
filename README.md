# Performance LAB

Performance LAB 是推理性能测试的本地工作台，覆盖标准用例、测试设计、结果导入和模型性能基线。本机候选版本为 V1.0.9.4，构建数据沿用原 V1.0.9.1 交付包。

## 目录结构

| 路径 | 用途 |
| --- | --- |
| `src/` | 页面模板、样式、工作台与数据治理逻辑 |
| `data/` | 本地构建数据的使用说明 |
| `docs/` | 系统设计与数据契约 |
| `qa/` | 现行浏览器回归、HTTP 与启动测试 |
| `build.py` | 生成普通端和管理员端 HTML |
| `start_local.py`、`start.bat`、`start.sh` | 启动本地工作台 |
| `dist/` | 本地构建产物，由 Git 忽略 |

## 构建和启动

使用 Python 3.10 或更高版本，从工程根目录运行以下命令。将示例路径替换为原交付包内的 `data/` 目录。构建使用 Python 标准库。

```text
python build.py --data-dir "<原工程包的 data 目录>"
python build.py --check --data-dir "<原工程包的 data 目录>"
python start_local.py
```

本地服务地址为 [普通工作台](http://127.0.0.1:8765/) 和 [管理员工作台](http://127.0.0.1:8765/admin.html)。使用当前工作区时，沿用原浏览器和 `http://127.0.0.1:8765/`。浏览器工作区存放测试套和 Run，备份与恢复从管理员工作台进入。

## 运行验收

```text
python -m pip install -r requirements-qa.txt
python -m playwright install chromium
python -X utf8 qa/test_port_restart.py
python -X utf8 qa/test_http.py
```

测试使用临时端口或隔离浏览器。若复用本机浏览器程序，可将 `PLAYWRIGHT_CHROMIUM_EXECUTABLE` 设为 Chromium 或 Chrome 的可执行文件路径。运行下列浏览器回归前，将原交付包的 V1.0.3 和 V1.0.7 两份工作区 JSON 放入本地 `private_workspace/`。全量回归还需从本地交付目录补齐 `.gitignore` 列出的 6 个专用脚本。输出位于 `qa/output/`。

```text
python -X utf8 qa/test109_e2e.py
python -X utf8 qa/run109_regression.py
```

## 复制测试套

从「历史测试套」选择「复制为新套」。Step05 带入原套的冻结用例。若需增加或切换路径，可返回 Step04，核对每路径用例数和合计，再进入 Step05～Step07 确认并生成。启用双路径时分别下载两个配置包。缺失参数需绑定后才能导出，W07 需核对所选路径的有效容量。详见[升级说明](docs/V1.0.9.4_升级说明.md)。

## 基础负载库维护

从管理员工作台进入「基础负载库」。固定长度负载可新增或复制，输入和输出以 Token 为单位。预览派生评价点后保存，新修订立即供新建测试套选用。W07 继续由最长序列专用配置计算长度。

浏览器专项使用隔离端口和临时工作区。可选的历史备份用于核对冻结配置和已发布结果，测试按原路径只读载入。

```text
python -X utf8 qa/test_workload_catalog.py --workspace "<本地历史工作区备份>"
```

## 基线导航与配置管理

在左侧「模型性能基线」切换基线总览、基线查询、基线对比、版本分析、硬件分析和配置明细。「同 Case 双路径对比」从基线对比进入。

从管理员控制台进入「测试规划与规范 → 配置管理」。新增、复制或编辑选项，设置启停、顺序和新草稿默认值。Step02 选择模型、量化和设备。Step03 选择引擎版本、部署形态和产品组合。CANN、驱动和固件支持常用值及手填。若打开的草稿引用已改名、停用或缺失的选项，页面保留原值并提示处理。已冻结套可照常读取原配置。

共享版从 SQLite 加载选项。管理员维护使用本机管理入口，本机普通端继续承担结果发布。见下方的共享运行与恢复说明。

## 公共前缀比例

基础负载使用 0～1 的公共前缀比例。新建用例可在 Step05 编辑本次配置，Step06 核对，Step07 冻结。结果回填为空时继承对应冻结配置，冲突可保存为异常批次。管理员可以从「原型评审说明」登记历史完整配置包，补充可关联的 CONF 证据。纯 D 继续按原执行协议。 [专项设计与验收](docs/公共前缀比例归一化_设计与验收.md)

## 数据和交付记录

原交付包存放原始数据及导入记录、工作区快照、参考表格、模板示例和历史验收证据。两份应用构建数据也从原包读取，生成的两个 HTML 均包含历史数据。

应用支持导出配置并回填结果。现场 AISBench 执行由已有测试流程负责。 [系统设计与数据契约](docs/系统设计与数据契约.md)


## 单人共享版

同一 SQLite 工作区由公网普通工作台及本机管理员入口共用。[需求、设计与测试方案](docs/单人共享版_需求设计与测试方案.md) · [运行与恢复](docs/单人共享版_运行与恢复.md)。


## 本机发布台

使用 Python 3.10 或更新版本启动。执行端到端验收时，QA Python 需要装有 `requirements-qa.txt`，部署使用现有 Windows 共享版以及 PowerShell 7。

```powershell
python deploy/release_console.py --repo "<源码仓库>" --install-root "<共享版安装根目录>" --data "<本地 data 目录或原交付 ZIP>" --qa-python "<QA Python 路径>" --browser "<Edge 或 Chromium 路径>" --public-url "http://<现有公网入口>"
```

在本机打开 `http://127.0.0.1:8788/`。Node.js 可使用 PATH 中的 Node、QA Python 自带的 Playwright Node，或显式配置 `--node`。提交使用 Git 配置中的 `user.name` 和 `user.email`，推送使用本机 Git 凭据。构建与验收读取当前提交的快照，任务日志和回滚文件保存到共享版安装目录的 `private/`。

[本机发布台设计与验收范围](docs/本机发布台设计.md)
