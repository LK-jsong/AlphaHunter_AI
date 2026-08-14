from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph


ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "01_Design_Documents"
ACCENT = "087D92"
HEADER = "0B3142"
LIGHT = "DCEEF2"


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shading = tc_pr.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        tc_pr.append(shading)
    shading.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=90, start=110, bottom=90, end=110) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for name, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{name}"))
        if node is None:
            node = OxmlElement(f"w:{name}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def set_run_font(run, size: float = 9, bold: bool = False, color: str | None = None) -> None:
    run.font.name = "Yu Gothic"
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Yu Gothic")
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def style_paragraph(paragraph, size: float = 9, bold: bool = False, color: str | None = None) -> None:
    for run in paragraph.runs:
        set_run_font(run, size, bold, color)
    paragraph.paragraph_format.space_after = Pt(4)
    paragraph.paragraph_format.line_spacing = 1.15


def add_heading(doc: Document, text: str, level: int) -> None:
    paragraph = doc.add_heading(text, level=level)
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.space_before = Pt(12 if level == 1 else 8)
    paragraph.paragraph_format.space_after = Pt(5)
    for run in paragraph.runs:
        set_run_font(run, 14 if level == 1 else 11, True, ACCENT if level == 1 else HEADER)


def add_body(doc: Document, text: str, style: str | None = None) -> None:
    paragraph = doc.add_paragraph(text, style=style)
    style_paragraph(paragraph, 9)


def insert_paragraph_after(paragraph, text: str, style: str | None = None) -> Paragraph:
    new_element = OxmlElement("w:p")
    paragraph._p.addnext(new_element)
    inserted = Paragraph(new_element, paragraph._parent)
    if style:
        inserted.style = style
    inserted.add_run(text)
    style_paragraph(inserted, 9)
    return inserted


def replace_header_text(doc: Document, old: str, new: str) -> None:
    for section in doc.sections:
        for header in (section.header, section.first_page_header, section.even_page_header):
            for paragraph in header.paragraphs:
                for run in paragraph.runs:
                    if old in run.text:
                        run.text = run.text.replace(old, new)


def add_bullets(doc: Document, items: list[str]) -> None:
    for item in items:
        add_body(doc, item, "List Bullet")


def add_table(
    doc: Document,
    headers: list[str],
    rows: list[list[str]],
    widths: list[float] | None = None,
) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for index, text in enumerate(headers):
        cell = table.rows[0].cells[index]
        cell.text = text
        set_cell_shading(cell, HEADER)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        if widths:
            cell.width = Inches(widths[index])
        for paragraph in cell.paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            style_paragraph(paragraph, 8.5, True, "FFFFFF")
        set_cell_margins(cell)
    set_repeat_table_header(table.rows[0])
    for row_index, values in enumerate(rows):
        cells = table.add_row().cells
        for index, text in enumerate(values):
            cell = cells[index]
            cell.text = str(text)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if widths:
                cell.width = Inches(widths[index])
            if row_index % 2:
                set_cell_shading(cell, "F3F8FA")
            for paragraph in cell.paragraphs:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if index in {0, 1, 2} else WD_ALIGN_PARAGRAPH.LEFT
                style_paragraph(paragraph, 8.2)
            set_cell_margins(cell)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def add_callout(doc: Document, title: str, text: str) -> None:
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    cell = table.cell(0, 0)
    set_cell_shading(cell, LIGHT)
    cell.text = ""
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run(f"{title}\n")
    set_run_font(run, 9, True, ACCENT)
    run = paragraph.add_run(text)
    set_run_font(run, 8.8)
    set_cell_margins(cell, 140, 160, 140, 160)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def update_system_design() -> Path:
    source = DOCS / "AlphaHunter_AI_系统设计书_V1.0.docx"
    output = DOCS / "AlphaHunter_AI_系统设计书_V1.1.docx"
    doc = Document(source)
    replace_header_text(doc, "V1.0", "V1.1")
    doc.paragraphs[1].text = doc.paragraphs[1].text.replace("V1.0", "V1.1")
    style_paragraph(doc.paragraphs[1], 20, True, HEADER)
    metadata = doc.tables[0]
    metadata.cell(4, 1).text = "2026-07-25"
    metadata.cell(5, 1).text = "V1.1 实装反映版：スキャン対象管理・Web画面・履歴保存を実装済み"

    doc.add_page_break()
    add_heading(doc, "18. V1.1 現行実装反映（2026-07-25）", 1)
    add_callout(
        doc,
        "適用優先順位",
        "本章は実装済みコードとSQLiteスキーマに基づく。既存の第7章、第9章、第10章と矛盾する場合は、本章のV1.1仕様を優先する。",
    )
    add_heading(doc, "18.1 実装アーキテクチャ", 2)
    add_table(
        doc,
        ["層", "主要コンポーネント", "実装内容"],
        [
            ["Web", "web/index.html, styles.css, app.js", "日本語ダッシュボード、閾値入力、ランキング、履歴切替、銘柄詳細"],
            ["HTTP/API", "scripts/run_web.py", "標準ライブラリHTTPサーバー。静的配信、結果取得、再スキャンAPI"],
            ["業務ロジック", "app/scan_targets.py", "対象リストの追加・維持・退場リスク除外"],
            ["画面集計", "app/web_dashboard.py", "閾値検証、スキャン実行、履歴スナップショット保存・復元"],
            ["永続化", "SQLite", "対象、変更履歴、実行履歴、ランキング明細をrun_idとscan_datetimeで管理"],
        ],
        [0.8, 2.0, 3.6],
    )
    add_heading(doc, "18.2 スキャン処理フロー", 2)
    add_table(
        doc,
        ["順序", "処理", "要点"],
        [
            ["1", "市場データ更新", "保存済み日線から対象判定に必要な最新値を準備"],
            ["2", "対象リスト更新", "画面閾値を満たす新規銘柄を追記。既存対象は一時的な閾値外では削除しない"],
            ["3", "退場リスク除外", "非アクティブ、退場日到来、未解消の上場廃止警告、長期データ途絶を除外"],
            ["4", "評価", "対象リスト内の銘柄のみスコアを参照・ランキング化"],
            ["5", "履歴保存", "閾値、集計、ランキング明細を同一run_id・scan_datetimeで固定保存"],
        ],
        [0.55, 1.45, 4.4],
    )
    add_heading(doc, "18.3 スキャン閾値", 2)
    add_table(
        doc,
        ["設定", "既定値", "意味"],
        [
            ["最高株価", "上限なし", "指定時のみ、これを超える新規銘柄を対象外とする"],
            ["最低売買代金", "$250,000", "流動性の新規採用条件"],
            ["最低時価総額", "0（制限なし）", "指定時の新規採用条件"],
            ["データ有効日数", "14日", "最終市場データの許容経過日数"],
        ],
        [1.4, 1.4, 3.6],
    )
    add_body(doc, "最低株価はV1.1で廃止した。低価格であることだけを理由に対象外としない。")
    add_heading(doc, "18.4 Web画面仕様", 2)
    add_bullets(
        doc,
        [
            "初期表示は最新のscan_runと、それに紐づくscan_run_resultを表示する。",
            "画面入力した閾値を再スキャンAPIへ送信し、実行結果と同時にDBへ保存する。",
            "評価表示名は、Alpha＝上昇期待、Risk＝リスク、Net＝総合評価とする。",
            "評価ランキングの＜で過去、＞で新しい履歴へ移動する。ヘッダーの履歴選択でも直接移動できる。",
            "ランキングタイトルと銘柄詳細にスキャン日時をローカル時刻で表示する。DB保存値はUTC ISO-8601とする。",
        ],
    )
    add_heading(doc, "18.5 API仕様", 2)
    add_table(
        doc,
        ["Method", "Path", "用途"],
        [
            ["GET", "/api/health", "稼働確認"],
            ["GET", "/api/scan-results", "最新の保存済みスキャン結果を取得"],
            ["GET", "/api/scan-results?run_id={id}", "指定履歴の閾値・集計・ランキングを取得"],
            ["POST", "/api/scan-targets/refresh", "画面閾値で再スキャンし、履歴を保存"],
        ],
        [0.8, 2.7, 2.9],
    )
    add_heading(doc, "18.6 履歴の不変性", 2)
    add_body(
        doc,
        "過去表示では最新のscore_dailyを再集計せず、選択したscan_run.run_idのscan_run_resultを取得する。これにより後続スコア更新後も、当時の順位、株価、上昇期待、リスク、総合評価、判定結果を再現できる。",
    )
    add_heading(doc, "18.7 運用上の制約", 2)
    add_bullets(
        doc,
        [
            "Web画面の再スキャンは保存済み市場データによる対象再判定であり、外部データ取得やスコア再計算は実行しない。",
            "外部データ更新とスコア再計算を含む一括処理はscripts/run_pipeline.pyを使用する。",
            "既存対象は退場・退場リスク条件に該当した場合のみ対象リストから削除する。",
        ],
    )
    doc.save(output)
    return output


SCAN_TABLES = {
    "C.2 scan_target（現在のスキャン対象）": [
        ["stock_id", "INTEGER", "PK / FK", "対象銘柄"],
        ["added_date", "TEXT", "NOT NULL", "初回追加日"],
        ["last_qualified_date", "TEXT", "NOT NULL", "直近で採用閾値を満たした日"],
        ["reference_trade_date", "TEXT", "NOT NULL", "判定に用いた市場日"],
        ["reference_price", "REAL", "NOT NULL", "判定時株価"],
        ["reference_dollar_volume", "REAL", "NOT NULL", "判定時売買代金"],
        ["scan_datetime", "TEXT", "NOT NULL", "最終スキャン日時（UTC ISO-8601）"],
        ["updated_at", "TEXT", "NOT NULL", "更新日時"],
    ],
    "C.3 scan_target_change（追加・除外履歴）": [
        ["change_id", "INTEGER", "PK", "変更履歴ID"],
        ["stock_id", "INTEGER", "FK / NOT NULL", "対象銘柄"],
        ["change_date", "TEXT", "NOT NULL", "変更日"],
        ["change_type", "TEXT", "CHECK", "ADDED / REMOVED"],
        ["reason", "TEXT", "NOT NULL", "閾値充足または除外理由"],
        ["scan_datetime", "TEXT", "NOT NULL", "変更を確定したスキャン日時"],
        ["created_at", "TEXT", "NOT NULL", "レコード作成日時"],
    ],
    "C.4 scan_run（スキャン実行履歴）": [
        ["run_id", "INTEGER", "PK", "スキャン実行ID"],
        ["scan_date", "TEXT", "NOT NULL", "基準日"],
        ["scan_datetime", "TEXT", "NOT NULL", "スキャン日時（UTC ISO-8601）"],
        ["started_at / completed_at", "TEXT", "NOT NULL", "処理開始・完了日時"],
        ["min_price", "REAL", "互換列", "V1.1では常に0。判定には使用しない"],
        ["max_price", "REAL", "NULL可", "最高株価閾値"],
        ["min_dollar_volume", "REAL", "NOT NULL", "最低売買代金"],
        ["min_market_cap", "REAL", "NOT NULL", "最低時価総額"],
        ["max_market_age_days", "INTEGER", "NOT NULL", "市場データ有効日数"],
        ["target_count", "INTEGER", "NOT NULL", "対象銘柄数"],
        ["added_count / removed_count", "INTEGER", "NOT NULL", "追加・除外件数"],
        ["evaluated_count", "INTEGER", "NOT NULL", "評価済み件数"],
        ["status", "TEXT", "NOT NULL", "COMPLETED等"],
    ],
    "C.5 scan_run_result（ランキングスナップショット）": [
        ["run_id + stock_id", "INTEGER", "複合PK / FK", "実行と銘柄の一意キー"],
        ["rank_no", "INTEGER", "NOT NULL", "当時の順位"],
        ["scan_datetime", "TEXT", "NOT NULL", "scan_runと同一のスキャン日時"],
        ["ticker / company_name / exchange", "TEXT", "NOT NULL", "当時の銘柄表示情報"],
        ["price / dollar_volume", "REAL", "NOT NULL", "当時の市場値"],
        ["alpha_score", "REAL", "NOT NULL", "上昇期待"],
        ["risk_score", "REAL", "NOT NULL", "リスク"],
        ["net_score", "REAL", "NOT NULL", "総合評価"],
        ["rating / target_status", "TEXT", "NOT NULL", "評価と新規・継続状態"],
        ["added_date", "TEXT", "NOT NULL", "対象追加日"],
        ["last_qualified_date", "TEXT", "NOT NULL", "最終適格日"],
        ["score_date / market_date", "TEXT", "NULL可", "評価日と市場データ日"],
        ["explanation", "TEXT", "NOT NULL", "評価説明"],
        ["is_listed", "INTEGER", "CHECK 0/1", "上場状態チェック"],
        ["warning_free", "INTEGER", "CHECK 0/1", "上場廃止警告なし"],
        ["data_current", "INTEGER", "CHECK 0/1", "市場データ正常"],
    ],
}


def update_database_design() -> Path:
    source = DOCS / "AlphaHunter_AI_数据库详细设计书_V1.0.docx"
    output = DOCS / "AlphaHunter_AI_数据库详细设计书_V1.1.docx"
    doc = Document(source)
    replace_header_text(doc, "V1.0", "V1.1")
    doc.paragraphs[1].text = doc.paragraphs[1].text.replace("V1.0", "V1.1")
    style_paragraph(doc.paragraphs[1], 20, True, HEADER)
    metadata = doc.tables[0]
    metadata.cell(1, 1).text = "V1.1"
    metadata.cell(2, 1).text = "2026-07-25"
    metadata.cell(3, 1).text = "MVP Phase 1 - Web Scan History"
    insert_paragraph_after(
        doc.paragraphs[21],
        "附录 C. V1.1 実装反映（スキャン管理・履歴）",
        "List Number",
    )

    doc.add_page_break()
    add_heading(doc, "附录 C. V1.1 実装反映（スキャン管理・履歴）", 1)
    add_callout(
        doc,
        "スキーマ優先順位",
        "本附录はapp/schema.sqlの現行実装に基づく。既存章のテーブル名・列定義と異なる場合は、本附录およびapp/schema.sqlを優先する。",
    )
    add_heading(doc, "C.1 関係モデル", 2)
    add_body(
        doc,
        "stock_master 1─1 scan_target / stock_master 1─N scan_target_change / scan_run 1─N scan_run_result / stock_master 1─N scan_run_result",
    )
    add_body(
        doc,
        "scan_targetは現在状態、scan_target_changeは追加・除外イベント、scan_runは実行単位、scan_run_resultは画面再現用の固定ランキングである。",
    )
    for heading, rows in SCAN_TABLES.items():
        add_heading(doc, heading, 2)
        add_table(doc, ["字段", "类型", "约束", "说明"], rows, [1.9, 1.05, 1.25, 3.0])
    add_heading(doc, "C.6 scan_datetime 整合性規則", 2)
    add_bullets(
        doc,
        [
            "1回のスキャン開始時にUTC ISO-8601日時を1つ生成し、対象4テーブルへ同じ値を渡す。",
            "scan_targetは最終処理日時へ更新し、scan_target_changeは追加・除外発生時の日時を保存する。",
            "scan_run.scan_datetimeと同一run_idのscan_run_result.scan_datetimeは必ず一致させる。",
            "既存DBの移行時は、scan_runはcompleted_at、scan_run_resultは親scan_run、scan_target系はupdated_at/created_atから補完する。",
        ],
    )
    add_heading(doc, "C.7 履歴取得クエリ", 2)
    query = doc.add_paragraph(style="CodeBlock")
    query.add_run(
        "SELECT r.*, d.*\n"
        "FROM scan_run r\n"
        "LEFT JOIN scan_run_result d ON d.run_id = r.run_id\n"
        "WHERE r.run_id = :run_id\n"
        "ORDER BY d.rank_no;"
    )
    style_paragraph(query, 8)
    add_body(
        doc,
        "画面履歴ではscore_dailyやstock_dailyの最新行を再結合しない。これにより過去ランキングの不変性を保証する。",
    )
    add_heading(doc, "C.8 主要インデックス・制約", 2)
    add_table(
        doc,
        ["对象", "定义", "目的"],
        [
            ["scan_run", "idx_scan_run_datetime(scan_datetime DESC)", "最新履歴の高速取得"],
            ["scan_run_result", "PK(run_id, stock_id)", "実行内の銘柄重複防止"],
            ["scan_run_result", "idx_scan_run_result_datetime(scan_datetime DESC, rank_no)", "日時・順位検索"],
            ["scan_target_change", "UNIQUE(stock_id, change_date, change_type)", "同日同種変更の重複防止"],
        ],
        [1.35, 3.25, 2.6],
    )
    doc.save(output)
    return output


def update_sds() -> Path:
    source = DOCS / "AlphaHunter_AI_SDS_V1.0.docx"
    output = DOCS / "AlphaHunter_AI_SDS_V1.1.docx"
    doc = Document(source)
    doc.paragraphs[0].text = "AlphaHunter AI Software Design Specification V1.1"
    style_paragraph(doc.paragraphs[0], 18, True, HEADER)
    doc.paragraphs[1].text = "Master implementation baseline as of 2026-07-25."
    style_paragraph(doc.paragraphs[1], 10)
    add_heading(doc, "V1.1 Implemented Baseline", 1)
    add_table(
        doc,
        ["Area", "Implementation status"],
        [
            ["Scan universe", "Persistent target list; threshold-based admission; delisting-risk removal"],
            ["Thresholds", "Maximum price, minimum dollar volume, minimum market cap, market-data age"],
            ["Web dashboard", "Japanese scan results, filters, ranking, detail panel, rescan"],
            ["History", "Immutable scan_run / scan_run_result snapshots with previous/next navigation"],
            ["Time integrity", "Shared UTC scan_datetime across target, change, run and result tables"],
            ["Verification", "30 automated tests passing as of 2026-07-25"],
        ],
        [1.5, 4.6],
    )
    add_heading(doc, "Core Runtime Flow", 2)
    add_bullets(
        doc,
        [
            "Refresh stored market data.",
            "Build or update the persistent scan target list before evaluation.",
            "Append newly qualified stocks; remove inactive, delisted or high-delisting-risk stocks.",
            "Evaluate only current targets and persist a ranked snapshot.",
            "Load historical screens from the selected run snapshot, not from current scores.",
        ],
    )
    add_heading(doc, "Primary Runtime Files", 2)
    add_table(
        doc,
        ["File", "Responsibility"],
        [
            ["app/scan_targets.py", "Target admission, retention and removal"],
            ["app/web_dashboard.py", "Threshold validation, scan execution and history snapshots"],
            ["scripts/run_web.py", "Local HTTP/API server"],
            ["web/index.html / app.js / styles.css", "Dashboard presentation and interactions"],
            ["app/schema.sql", "Authoritative SQLite schema"],
        ],
        [2.5, 3.6],
    )
    add_heading(doc, "Operational Notes", 2)
    add_bullets(
        doc,
        [
            "Run the dashboard with: python scripts/run_web.py",
            "The web Rescan action uses stored market data and does not fetch external data or recalculate scores.",
            "Use scripts/run_pipeline.py for market refresh, target update and score recalculation.",
            "Database timestamps are UTC ISO-8601; the dashboard renders local time.",
        ],
    )
    doc.save(output)
    return output


def main() -> None:
    update_system_design()
    update_database_design()
    update_sds()
    print("Updated 3 design documents.")


if __name__ == "__main__":
    main()
