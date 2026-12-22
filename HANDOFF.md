# PrivacyShield v3.1 开发交接说明

本文面向继续维护本项目的队友或其代码 Agent。运行、安装和用户操作见 `README.md`；这里说明代码入口、数据流、扩展点与验收命令。

## 1. 启动与目录

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe src\app.py
```

`src/main.py` 仅保留兼容入口，也会调用 `app.main`。界面使用 Flet 1.1.4。模型位于 `models/deberta-v3-base_finetuned_ai4privacy_v2/`，运行时设置 `local_files_only=True`。

核心模块：

| 文件 | 职责 |
|---|---|
| `src/app.py` | 主界面、候选项展示、三档批量审核、扫描双进度条、设置页返回、顶部语言切换 |
| `src/privacy_shield/models.py` | 8 类敏感信息、`Candidate`、Full/Label/Partial 配置与验证 |
| `src/privacy_shield/detection.py` | 字段表头、显式标签、正则、已知姓名列表，以及规则与 NLP 合并 |
| `src/privacy_shield/nlp_detection.py` | 本地 DeBERTa 推理、长文本滑窗、字符位置映射、置信度 |
| `src/privacy_shield/processors.py` | Excel/Word 扫描、最终脱敏、审查稿着色与写后核验 |
| `src/privacy_shield/service.py` | 批处理事务、源文件哈希检查、唯一命名与原子发布 |
| `src/privacy_shield/audit.py` | 中英文审计工作簿；不写原文或 Partial 保留片段 |
| `src/privacy_shield/settings_store.py` | `AppSettings` JSON 持久化、默认值与容错 |
| `src/privacy_shield/localization.py` | 中英文文案与警告本地化 |

## 2. 处理链路

1. `PrivacyShieldService.scan_files(paths, DetectionConfig, progress=None)` 对每个文件计算 SHA-256，再调用 `scan_excel` 或 `scan_word`。可选 `progress` 接收 `file_index / file_count / file_name / file_progress / overall_progress / stage` 字典；Flet 工作线程只写快照，由界面主循环刷新控件。
2. 每个单元格或段落生成 `Candidate`：类别、原文、字符区间、所在位置、规则来源、置信度、等级、是否仅 NLP 命中。
3. 规则命中默认 `approved=True`；仅 NLP 命中默认 `approved=False` 且 `status="needs_review"`。同一区间同时命中规则与 NLP 时保留规则身份并合并置信度与证据。
4. 用户在 Flet 界面逐项或按 `high / medium / low` 批量修改 `Candidate.approved` 和 `mask_mode`。
5. `export_review_batch(batch, output_dir)` 输出到 `<output_dir>/review_copies/`，文件名为 `F001_REVIEW_UNSAFE_<batch>.xlsx/docx`。保留原文，按三档暖色着色，不写审计。
6. `export_batch(batch, output_dir, masking, language)` 从原始文件生成最终脱敏件，重新打开核验，再写 `privacy_shield_audit_<batch>.xlsx`。

源文件从不被覆盖。扫描后源文件哈希变化、核验不一致或写入失败时，不交付该输出文件；临时文件会被清理。

### v3.1 审核列表布局

- 主区域 `Row` 使用 `CrossAxisAlignment.STRETCH`，让左侧设置栏和右侧审核面板获得一致的紧约束高度；这修复了右栏内容只按固有高度绘制、下半屏露出灰色空白的问题。
- 候选项使用 `ListView(build_controls_on_demand=False)`，并按窗口高度与警告区占用计算显式 `height`。不要再把它改为仅依赖 `expand=True` 的嵌套滚动控件；Flet 1.1.4 在这种层级下可能测得零高度。
- 原始敏感值位于独立且可选择的文本行，不依赖固定宽度列，因此窄窗口中不会被其他字段挤出。
- “导出先行审查版本”和“导出最终脱敏版本”操作栏固定在候选项列表上方，不随列表滚动；窗口高度不足时，优先压缩列表视口，而不是把操作按钮推到窗口底部之外。

## 3. 识别与置信度

普通规则覆盖姓名、邮箱、电话、薪资、个人编号、生日和地址。表头别名支持常见英文和中文列名；自由文本中的姓名可由已知姓名列表补充。`org` 是 v3 新增类别。

NLP 只接收以下 AI4Privacy 标签：

- 姓名：`FIRSTNAME`、`LASTNAME`、`MIDDLENAME`、`PREFIX`
- 地址：`STREET`、`CITY`、`STATE`、`COUNTY`、`BUILDINGNUMBER`、`ZIPCODE`、`SECONDARYADDRESS`
- 机构：`COMPANYNAME`

推理将 token 概率聚合到单词，再合并同类相邻词。实体置信度取组成词的最低概率，低于 `0.30` 丢弃。`tier_for_confidence` 的阈值为：高 `>=0.85`，中 `>=0.60`，低 `<0.60`。这是人工审核排序信号，不是统计校准后的准确率。

长文本采用 `MAX_TOKENS=512`、`STRIDE=96` 的溢出切块，并把 offset 映射回原字符位置。模型调用由 `RLock` 串行保护并缓存。模型按需加载：批次开始时不再预加载，只有第一条符合条件的自由长文本才触发 `find_entities`；仅含结构化列的批次返回 `nlp_status="not_needed"`，不会启动模型。模型失败会抛出受控 `NlpUnavailable`，批处理回退到规则，不把异常原文写进报告。

### v3.1 NLP 触发边界

- Excel 中被敏感表头映射的单元格（如 `Name`、`Email`）直接用 `field-context` 规则处理，不传入 NLP；短结构化值同样跳过。
- Excel 长文本列由 `LONG_TEXT_HEADER_ALIASES` 识别，包括 `Details / Notes / Remarks / Description / Comments / 备注 / 详细信息` 等；该列文本达到 `NLP_MIN_LONG_TEXT_LENGTH = 24` 个字符才传入 NLP。
- 未命中长文本表头且未被识别为敏感列的 Excel 文本，只有达到 `NLP_MIN_UNLABELLED_TEXT_LENGTH = 60` 个字符才作为自由长文本传入 NLP，避免逐格推理。
- Word 正文段落和非敏感表格文本达到 24 个字符才传入 NLP；敏感表头列和短字段跳过。所有单元格与段落仍会执行正则、标签和已知姓名等规则。
- `ProcessorScan.nlp_blocks` 记录实际进入 NLP 的文本块数，供服务层判断 `active / not_needed`；`detect_text(..., allow_nlp=False)` 可在不改写配置对象的情况下关闭单块 NLP。

## 4. 脱敏规则

- `FullMaskSettings`：符号、固定长度或与原文长度相同。
- `LabelMaskSettings`：左右括号 + 每个类别独立内容，例如 `<MAIL>`。
- `PartialMaskSettings`：每类独立配置；`keep_mode` 为 `end/start/both/middle`，控制保留位数、中间跳过与显示长度；每个隐藏区段使用固定 `mask_length` 或与实际隐藏长度相同。
- 安全边界：保留内容若不短于整个原值，则全遮盖，避免短号码泄露。

`MaskingSettings.render(value, category, mode)` 是唯一渲染入口。最终导出与界面预览都调用它；修改规则时不要另写一套替换逻辑。

## 5. 审查稿格式

- Excel：对包含已批准候选项的单元格整体设置纯色填充；同一格含多个等级时使用最弱等级。颜色：高 `FFF1D6`、中 `FFD49A`、低 `F4A261`。原单元格值保持不变。
- Word：沿 run 边界拆分并给精确字符区间添加 `w:shd`，保留正文不变。写后重新打开检查每个字符区间的覆盖范围与颜色。
- 审查稿仍包含敏感原文，文件名显式带 `REVIEW_UNSAFE`，界面提示仅限内部审查。

## 6. 设置与语言

`AppSettings` 默认英文、`~/PrivacyShield/outputs` 和默认脱敏规则。配置文件默认 `~/PrivacyShield/settings.json`，测试可通过 `PRIVACYSHIELD_SETTINGS_PATH` 隔离。保存采用同目录临时文件 + `os.replace`。

顶部 `EN / 中文` 立即持久化语言；设置页语言在点击“保存设置”后生效。设置页顶部“返回 / Back”与底部“取消”都会丢弃草稿；恢复默认只重置草稿，仍须保存。`review_copies` 与最终输出同属默认输出目录。`github_url` 已预留，按钮在仓库上传前保持禁用。

v3.1 界面统一使用 `UI_FONT = "DengXian"`（Windows 中“等线”字体的规范族名）。`_text()` 默认显式设置等线字体与 `W_400`；按钮、输入框、复选框和全部下拉选项均通过 `_plain_style()` 使用同一字体和常规字重，避免同一行混合粗细。

最终导出时把当前语言传给 `write_audit_report`，因此英文界面生成英文审计，中文界面生成中文审计。审计中的类别、等级、状态、表头、工作表名和警告摘要都会本地化，且 Replacement 对 Partial 固定写 `[PARTIAL]`。

## 7. 验证与继续开发

运行全部测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

`tests/test_nlp.py` 会实际加载本地模型，耗时数秒；`tests/test_v3_features.py` 覆盖自定义规则、设置读写、三份颜色审查稿、中文审计和设置页回调；`tests/test_v31_features.py` 覆盖候选项可见性、NLP 跳过规则、按需模型加载、双层进度、返回按钮与等线常规字重；`tests/test_ui_callbacks.py` 是 Flet 控件回调测试，不等同于人工桌面验收。

评估新旧 NLP：

```powershell
.\.venv\Scripts\python.exe evaluate.py samples --out evaluation_results
```

`examples/evaluation` 是旧 spaCy 版本历史数据。发布 v3 指标前必须用上述命令重新运行 DeBERTa。扩展新类别时同步更新：`models.py` 的类别和标签映射、`detection.py` 的规则、`nlp_detection.py` 的类别映射、处理器的安全替换、审计本地化及测试。
