"""Small dependency-free English / Simplified Chinese UI copy catalog."""

from __future__ import annotations


_MESSAGES: dict[str, tuple[str, str]] = {
    "app_eyebrow": ("PRIVACYSHIELD / REVIEWABLE REDACTION", "PRIVACYSHIELD / 可审核文档脱敏"),
    "app_subtitle": (
        "Scan, review, redact and reopen external-sharing documents for verification. Source files are never overwritten.",
        "扫描、审核、脱敏并重新打开文件进行核验。源文件永远不会被覆盖。",
    ),
    "edition": ("ENGLISH EDITION", "中文版"),
    "local_processing": ("LOCAL PROCESSING", "本地处理"),
    "formats": ("EXCEL + WORD", "EXCEL + WORD"),
    "settings": ("Settings", "设置"),
    "input_files": ("Input files", "输入文件"),
    "choose_files": ("Choose files", "选择文件"),
    "choose_folder": ("Choose folder", "选择文件夹"),
    "clear": ("Clear", "清空"),
    "no_files": ("No files selected", "尚未选择文件"),
    "files_count": ("{count} files", "{count} 个文件"),
    "formats_only": (".xlsx / .docx only", "仅支持 .xlsx / .docx"),
    "categories": ("Sensitive categories", "敏感信息类别"),
    "category_option": ("{name}  {label}", "{name}  {label}"),
    "nlp_checkbox": (
        "Use local NLP for English names, addresses and organizations",
        "使用本地 NLP 识别英文姓名、地址和机构名称",
    ),
    "nlp_ready": (
        "Bundled offline model ready. NLP suggestions always require your approval.",
        "项目内置离线模型已就绪；NLP 给出的建议默认须经人工批准。",
    ),
    "advanced_title": ("Advanced detection settings", "高级识别设置"),
    "advanced_subtitle": ("Known names and personal ID format", "已知姓名与个人编号格式"),
    "name_list_label": ("Optional name list", "可选姓名列表"),
    "name_list_hint": (
        "One name per line; used for known names in free text",
        "每行一个姓名，用于匹配自由文本中已知的姓名",
    ),
    "id_label": ("Personal ID regex", "个人编号正则"),
    "advanced_helper": (
        "Date of birth and address rely on headers or explicit labels. NLP adds English name, address and organization suggestions only for eligible long-text fields.",
        "出生日期与地址依靠表头或显式标签识别；NLP 仅对符合条件的长文本补充英文姓名、地址和机构名称建议，交由人工确认。",
    ),
    "output": ("Output", "输出"),
    "output_folder": ("Output folder", "输出目录"),
    "choose_output_tooltip": ("Choose output folder", "选择输出目录"),
    "output_note": (
        "Duplicate names receive a numeric suffix. Audit reports never store raw sensitive values.",
        "重名文件会自动追加序号；审计报告不会保存任何敏感信息原文。",
    ),
    "scan_files": ("Scan files", "扫描文件"),
    "scan_preparing": ("Preparing files...", "正在准备文件…"),
    "scan_overall_progress": (
        "Overall progress · {current}/{total} files · {percent}%",
        "总体进度 · 第 {current}/{total} 个文件 · {percent}%",
    ),
    "scan_current_progress": (
        "Current file · {file} · {percent}%",
        "当前文件 · {file} · {percent}%",
    ),
    "review_waiting": ("Waiting for a scan", "等待扫描"),
    "review_waiting_body": (
        "Review each detected value and choose Full, Label or optional Partial masking. Only approved items enter the exported copy.",
        "逐项审核识别结果，并选择完全遮盖、标签替换或可选的部分遮盖。只有已批准的项目才会写入输出文档。",
    ),
    "no_candidates": ("No candidates detected", "未识别到候选项"),
    "no_candidates_body": (
        "Check the selected categories, name list or personal ID regex. Also confirm that the file structure is supported.",
        "请检查所选类别、姓名列表或个人编号正则，并确认文件结构受支持。",
    ),
    "status_initial": (
        "Select files and sensitive categories, then scan.",
        "请选择文件与敏感信息类别，然后开始扫描。",
    ),
    "status_invalidated": (
        "Detection settings changed. Scan again to update the review.",
        "识别设置已变化，请重新扫描以更新审核结果。",
    ),
    "status_scanning": (
        "Reading files and generating candidates...",
        "正在读取文件并生成候选项…",
    ),
    "status_exporting_review": (
        "Generating highlighted review copies. These files still contain sensitive values...",
        "正在生成带背景标记的先行审查版本；该版本仍包含敏感信息原文…",
    ),
    "status_exporting_final": (
        "Exporting masked copies, reopening them for verification and writing the audit report...",
        "正在导出脱敏文件、重新打开核验并生成审计报告…",
    ),
    "status_scan_complete": (
        "Scan complete: {files} files, {total} candidates, {warnings} warnings. {pending} suggestions awaiting approval. NLP: {nlp_status}.",
        "扫描完成：{files} 个文件，{total} 个候选项，{warnings} 条警告；{pending} 条建议待批准。NLP：{nlp_status}。",
    ),
    "status_export_final": (
        "Final export results: {exported} files delivered, {failed} failed; {verified} candidates verified, {warnings} warnings. Review the audit report.",
        "最终脱敏结果：已输出 {exported} 个文件，失败 {failed} 个；已核验 {verified} 个候选项，共 {warnings} 条警告。请查看审计报告。",
    ),
    "status_export_review": (
        "Review copies: {exported} files delivered, {failed} failed; {verified} highlights verified. These copies still contain sensitive values and are for internal review only.",
        "先行审查版本：已输出 {exported} 个文件，失败 {failed} 个；已核验 {verified} 处背景标记。该版本仍含敏感信息原文，仅限内部审查，请勿外发。",
    ),
    "status_scan_failed": ("Scan failed: {detail}", "扫描失败：{detail}"),
    "status_export_failed": ("Export failed: {detail}", "导出失败：{detail}"),
    "notify_select_files": (
        "Select Excel or Word files first.",
        "请先选择 Excel 或 Word 文件。",
    ),
    "notify_categories": (
        "Select at least one sensitive category.",
        "请至少选择一个敏感信息类别。",
    ),
    "notify_scan_complete": (
        "Scan complete: {count} candidates.",
        "扫描完成：共识别 {count} 个候选项。",
    ),
    "notify_no_batch": ("Complete a scan first.", "请先完成扫描。"),
    "notify_no_approved": (
        "There are no approved candidates.",
        "当前没有已批准的候选项。",
    ),
    "notify_output_required": (
        "Select an output folder.",
        "请选择输出目录。",
    ),
    "notify_open_failed": (
        "Could not open the output folder: {detail}",
        "无法打开输出目录：{detail}",
    ),
    "notify_saved": ("Settings saved.", "设置已保存。"),
    "notify_settings_invalid": (
        "Settings are invalid. Check symbols, lengths, brackets and label contents.",
        "设置无效，请检查遮盖符号、长度、括号和标签内容。",
    ),
    "stats_files": ("Files", "文件"),
    "stats_candidates": ("Candidates", "候选项"),
    "stats_approved": ("Approved", "已批准"),
    "approve_all": ("Approve all", "全部批准"),
    "reject_all": ("Reject all", "全部拒绝"),
    "approve_high": ("Approve High", "批准高置信"),
    "approve_medium": ("Approve Medium", "批准中置信"),
    "approve_low": ("Approve Low", "批准低置信"),
    "footer_note": (
        "Defaults: Full **** · Label [EMAIL] · Partial ****4567. Configure every rule in Settings. Only approved values are exported; final copies and review copies are verified after reopening.",
        "默认：完全遮盖 **** · 标签 [EMAIL] · 部分遮盖 ****4567，可在“设置”中自定义全部规则。仅导出已批准内容，最终脱敏版和先行审查版都会在重新打开后核验。",
    ),
    "export_review": ("Export review copy", "导出先行审查版本"),
    "export_final": ("Export final masked files", "导出最终脱敏版本"),
    "open_output_folder": ("Open output folder", "打开输出目录"),
    "approve": ("Approve", "批准"),
    "category": ("Category", "类别"),
    "source_value": ("Source value", "原始值"),
    "review_warnings": ("Review warnings", "审核警告"),
    "masking_method": ("Masking method", "脱敏方式"),
    "preview": ("Preview", "预览"),
    "tier_high": ("HIGH · Confident sensitive", "高 · 确信为敏感信息"),
    "tier_medium": ("MEDIUM · Needs human review", "中 · 需人工复核"),
    "tier_low": ("LOW · Review carefully", "低 · 低置信，建议重点复核"),
    "source_rule": ("Rule match", "规则命中"),
    "source_rule_detail": ("Rule: {rule}", "规则：{rule}"),
    "source_nlp": ("NLP suggestion · approval required", "NLP 建议 · 需人工批准"),
    "source_both": ("Rule + NLP · {confidence}%", "规则 + NLP · {confidence}%"),
    "mask_full": ("Full  {preview}", "完全遮盖  {preview}"),
    "mask_label": ("Label  {preview}", "标签替换  {preview}"),
    "mask_partial": ("Partial  {preview}", "部分遮盖  {preview}"),
    "pick_files_title": ("Select Excel or Word files", "选择 Excel 或 Word 文件"),
    "pick_input_folder_title": ("Select input folder", "选择输入文件夹"),
    "pick_output_folder_title": ("Select output folder", "选择输出文件夹"),
    "nlp_status_disabled": ("disabled", "未启用"),
    "nlp_status_active": ("active", "已启用"),
    "nlp_status_unavailable": ("unavailable, rules only", "不可用，已回退为规则识别"),
    "nlp_status_partial_fallback": ("partial fallback", "部分回退"),
    "nlp_status_not_applicable": ("not applicable", "不适用"),
    "nlp_status_not_needed": ("not needed", "无需运行"),
    "settings_title": ("Settings", "设置"),
    "settings_subtitle": (
        "Changes are applied only after you choose Save settings.",
        "所有修改仅在点击“保存设置”后生效。",
    ),
    "settings_language": ("Interface and audit language", "界面与审计报告语言"),
    "settings_language_note": (
        "The top EN / 中文 switch and this setting stay in sync. New audit reports follow the saved language.",
        "顶部 EN／中文 快捷切换与本设置保持同步；之后导出的审计报告跟随所选语言。",
    ),
    "settings_output": ("Default output directory", "默认输出目录"),
    "settings_output_note": (
        "Final files, audit reports and review_copies use this directory unless changed on the main page for the current session.",
        "最终脱敏文件、审计报告和 review_copies 均默认写入此目录；首页可临时修改本次输出位置。",
    ),
    "settings_full_title": ("Full masking", "完全遮盖规则"),
    "settings_full_desc": (
        "Replace the whole value with a chosen symbol, using either a fixed length or the original value length.",
        "使用自定义符号遮盖完整内容，可选择固定位数或与原文长度一致。",
    ),
    "mask_symbol": ("Mask symbol", "遮盖符号"),
    "fixed_length": ("Fixed length", "固定位数"),
    "match_original": ("Match original length", "与原文长度相同"),
    "settings_label_title": ("Label masking by category", "按类别配置标签替换"),
    "settings_label_desc": (
        "Customize bracket characters and the content in the middle separately for every category.",
        "可自定义左右括号，并为每个敏感类别分别设置括号中间的内容。",
    ),
    "open_bracket": ("Opening bracket", "左括号"),
    "close_bracket": ("Closing bracket", "右括号"),
    "label_content": ("{category} label content", "{category}标签内容"),
    "settings_partial_title": ("Partial masking by category", "按类别配置部分遮盖"),
    "settings_partial_desc": (
        "Choose the category, where original characters remain visible, and how much to reveal or hide.",
        "选择类别、保留原字符的位置与显示程度，并设置遮盖符号和长度。",
    ),
    "partial_category": ("Category to edit", "编辑类别"),
    "mask_length": ("Mask length per hidden run", "每段遮盖长度"),
    "match_hidden": ("Match each hidden run length", "遮盖段与隐藏字符等长"),
    "keep_mode": ("Reveal position", "显示原信息的位置"),
    "keep_end": ("End only", "仅显示末尾"),
    "keep_start": ("Start only", "仅显示开头"),
    "keep_both": ("Start and end", "显示开头和末尾"),
    "keep_middle": ("Middle only", "仅显示中间"),
    "keep_right": ("End characters shown", "末尾显示位数"),
    "keep_left": ("Start characters shown", "开头显示位数"),
    "middle_skip": ("Characters hidden before shown slice", "中间片段前隐藏的字符数"),
    "middle_length": ("Characters shown in middle", "中间显示字符数"),
    "partial_preview": ("Live rule preview: {preview}", "规则实时预览：{preview}"),
    "settings_github_title": ("Project repository", "项目 GitHub 链接"),
    "settings_github_note": (
        "Reserved for the public repository. This button will be enabled after the repository is uploaded.",
        "已预留 GitHub 仓库入口，待仓库上传后即可启用。",
    ),
    "github_soon": ("GitHub repository · Coming soon", "GitHub 仓库 · 即将上线"),
    "cancel": ("Cancel", "取消"),
    "back": ("Back", "返回"),
    "reset_defaults": ("Reset defaults", "恢复默认"),
    "save_settings": ("Save settings", "保存设置"),
    "settings_invalid": (
        "Settings are invalid. Check symbols, lengths, brackets and label contents.",
        "设置无效，请检查遮盖符号、长度、括号及标签内容。",
    ),
}


def normalize_language(language: str | None) -> str:
    return "zh" if language == "zh" else "en"


def tr(language: str, key: str, **values: object) -> str:
    language = normalize_language(language)
    if key not in _MESSAGES:
        return key
    template = _MESSAGES[key][1 if language == "zh" else 0]
    try:
        return template.format(**values)
    except (KeyError, IndexError):
        return template


def localize_warning(language: str, warning: str) -> str:
    if normalize_language(language) == "en":
        return warning
    mappings = (
        ("NLP unavailable", "NLP 不可用，本批次已回退为规则识别。"),
        ("NLP failed", "NLP 运行失败，后续内容已回退为规则识别。"),
        ("NLP skipped", "部分超长文本超过 NLP 支持上限，已跳过 NLP。"),
        ("Local English NLP is active", "本地英文 NLP 已启用，模型建议默认须经人工批准。"),
        ("English NLP was not used", "NLP 相关类别未启用，本批次未运行 NLP。"),
        ("NLP was enabled, but no eligible", "已启用 NLP，但未发现符合条件的长文本；结构化字段仅使用规则识别。"),
        ("Source changed", "源文件已变化，请重新扫描并审核。"),
        ("Read failed", "无法读取输入文件，请检查文件是否可读、未加密且格式有效。"),
        ("Export failed", "导出失败，未交付输出文件，请检查错误代码。"),
        ("header", "表头识别或页眉页脚覆盖需要人工检查。"),
        ("hidden", "已扫描隐藏工作表内容。"),
        ("hyperlink", "超链接目标未单独识别，需要人工检查。"),
        ("not scanned or removed", "存在未扫描或未清理的结构，请在分享前人工检查。"),
        ("not processed", "存在未处理的内容，请在分享前人工检查。"),
        ("review manually", "部分内容需要人工检查。"),
        ("Sheet names", "工作表名称、链接、公式及不支持内容可能保留敏感信息。"),
    )
    for keyword, translated in mappings:
        if keyword.casefold() in warning.casefold():
            return translated
    return "存在处理限制或警告，请在本地查看详情后再分享。"
