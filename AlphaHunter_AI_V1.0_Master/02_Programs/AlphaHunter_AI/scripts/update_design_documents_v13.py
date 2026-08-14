from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "01_Design_Documents"
ACCENT = "087D92"
HEADER = "0B3142"
LIGHT = "DCEEF2"


def set_run_font(run, size: float = 9, bold: bool = False, color: str | None = None) -> None:
    run.font.name = "Yu Gothic"
    fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
    fonts.set(qn("w:ascii"), "Yu Gothic")
    fonts.set(qn("w:hAnsi"), "Yu Gothic")
    fonts.set(qn("w:eastAsia"), "Yu Gothic")
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def style_paragraph(paragraph, size: float = 9, bold: bool = False, color: str | None = None) -> None:
    for run in paragraph.runs:
        set_run_font(run, size, bold, color)
    paragraph.paragraph_format.space_after = Pt(4)
    paragraph.paragraph_format.line_spacing = 1.15


def set_cell_shading(cell, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = properties.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        properties.append(shading)
    shading.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=90, start=110, bottom=90, end=110) -> None:
    properties = cell._tc.get_or_add_tcPr()
    margins = properties.first_child_found_in("w:tcMar")
    if margins is None:
        margins = OxmlElement("w:tcMar")
        properties.append(margins)
    for name, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = margins.find(qn(f"w:{name}"))
        if node is None:
            node = OxmlElement(f"w:{name}")
            margins.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def repeat_header(row) -> None:
    properties = row._tr.get_or_add_trPr()
    marker = OxmlElement("w:tblHeader")
    marker.set(qn("w:val"), "true")
    properties.append(marker)


def prevent_row_split(row) -> None:
    properties = row._tr.get_or_add_trPr()
    if properties.find(qn("w:cantSplit")) is None:
        properties.append(OxmlElement("w:cantSplit"))


def add_heading(doc: Document, text: str, level: int) -> None:
    paragraph = doc.add_heading(text, level=level)
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.space_before = Pt(12 if level == 1 else 8)
    paragraph.paragraph_format.space_after = Pt(5)
    for run in paragraph.runs:
        set_run_font(run, 14 if level == 1 else 11, True, ACCENT if level == 1 else HEADER)


def add_body(doc: Document, text: str, style: str | None = None) -> None:
    paragraph = doc.add_paragraph(text, style=style)
    style_paragraph(paragraph)


def add_bullets(doc: Document, items: list[str]) -> None:
    for item in items:
        add_body(doc, item, "List Bullet")


def add_callout(doc: Document, title: str, text: str) -> None:
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    cell = table.cell(0, 0)
    set_cell_shading(cell, LIGHT)
    cell.text = ""
    paragraph = cell.paragraphs[0]
    set_run_font(paragraph.add_run(f"{title}\n"), 9, True, ACCENT)
    set_run_font(paragraph.add_run(text), 8.8)
    set_cell_margins(cell, 140, 160, 140, 160)
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)


def add_table(doc: Document, headers: list[str], rows: list[list[str]], widths: list[float]) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for index, text in enumerate(headers):
        cell = table.rows[0].cells[index]
        cell.text = text
        cell.width = Inches(widths[index])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        set_cell_shading(cell, HEADER)
        set_cell_margins(cell)
        for paragraph in cell.paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            style_paragraph(paragraph, 8.3, True, "FFFFFF")
    repeat_header(table.rows[0])
    prevent_row_split(table.rows[0])
    for row_number, values in enumerate(rows):
        row = table.add_row()
        prevent_row_split(row)
        cells = row.cells
        for index, value in enumerate(values):
            cell = cells[index]
            cell.text = str(value)
            cell.width = Inches(widths[index])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if row_number % 2:
                set_cell_shading(cell, "F3F8FA")
            set_cell_margins(cell)
            for paragraph in cell.paragraphs:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if index == 0 else WD_ALIGN_PARAGRAPH.LEFT
                style_paragraph(paragraph, 8.1)
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)


def replace_in_headers(doc: Document, old: str, new: str) -> None:
    for section in doc.sections:
        for header in (section.header, section.first_page_header, section.even_page_header):
            for paragraph in header.paragraphs:
                for run in paragraph.runs:
                    if old in run.text:
                        run.text = run.text.replace(old, new)


def source_documents() -> tuple[Path, Path, Path]:
    candidates = list(DOCS.glob("*_V1.1.docx"))
    sds = next(path for path in candidates if path.name.startswith("AlphaHunter_AI_SDS"))
    database = next(path for path in candidates if len(Document(path).tables) > 25)
    system = next(path for path in candidates if path not in {sds, database})
    return system, database, sds


def update_system_design(source: Path) -> Path:
    output = source.with_name(source.name.replace("V1.1", "V1.3"))
    doc = Document(source)
    doc.paragraphs[1].text = doc.paragraphs[1].text.replace("V1.1", "V1.3")
    style_paragraph(doc.paragraphs[1], 20, True, HEADER)
    replace_in_headers(doc, "V1.1", "V1.3")
    metadata = doc.tables[0]
    metadata.cell(4, 1).text = "2026-07-29"
    metadata.cell(5, 1).text = "V1.3 現行実装反映版：情報取得・ニュース評価・Top20画面・運用自動化"

    doc.add_page_break()
    add_heading(doc, "19. V1.3 現行実装反映（2026-07-29）", 1)
    add_callout(
        doc,
        "適用優先順位",
        "本章は V1.3.0 の実装コード、app/schema.sql、設定例および自動テストに基づく。"
        "既存章または第18章と矛盾する場合は、本章の仕様を優先する。",
    )
    add_heading(doc, "19.1 実装アーキテクチャ", 2)
    add_table(
        doc,
        ["層", "主要コンポーネント", "責務"],
        [
            ["起動管理", "app/opend_process.py", "OpenDの接続確認、停止時の実行ファイル起動、タイムアウト管理"],
            ["市場データ", "app/market_data.py", "NASDAQ・NYSE・AMEXの通常取引銘柄、価格、業種、ニュース検索"],
            ["対象管理", "app/moomoo_universe.py / scan_targets.py", "銘柄マスター更新、取引不可銘柄の非活性化、対象追加・除外"],
            ["情報取得", "app/news_providers.py", "Alpacaニュース、FMPプレスリリース・決算予定、OpenDフォールバック"],
            ["情報融合", "app/news_intelligence.py", "関連判定、重複排除、イベント分類、ニュース・継続性スコア再計算"],
            ["Web/API", "app/web_dashboard.py / scripts/run_web.py", "Top20、対象一覧、シグナル、24時間ニュース、銘柄詳細、再スキャン"],
            ["定期運用", "run_information_pipeline.py / register_information_task.ps1", "SEC・ニュース・プレスリリース・決算予定の一括同期とタスク登録"],
        ],
        [0.85, 2.25, 3.35],
    )
    add_heading(doc, "19.2 再スキャン処理フロー", 2)
    add_table(
        doc,
        ["順序", "処理", "要点"],
        [
            ["1", "OpenD準備", "127.0.0.1:11111への接続を確認し、停止中なら設定されたOpenD.exeを起動する。"],
            ["2", "市場・銘柄同期", "最高株価を適用し、OTC・上場廃止・取引停止・非NORMAL状態を除外する。業種は取得失敗時も価格同期を継続する。"],
            ["3", "対象更新", "取引可能銘柄からscan_targetを更新し、追加・除外履歴を保存する。"],
            ["4", "情報取得対象選定", "ニュース反映前の総合評価上位50銘柄を候補とする。"],
            ["5", "情報取得", "AlpacaとFMPを使用し、両方が利用不能または失敗した場合だけOpenDニュースへフォールバックする。"],
            ["6", "情報融合", "関連銘柄を照合し、dedupe_hashで重複排除してnews_itemとevent_intelligenceへ保存する。"],
            ["7", "再評価", "直近7日ニュースと直近30日イベント継続性をAlpha Scoreへ反映する。"],
            ["8", "履歴保存", "同一日付の旧runを置換し、最新ランキング20件を固定スナップショットとして保存する。"],
        ],
        [0.55, 1.55, 4.35],
    )
    add_heading(doc, "19.3 情報ソースとフォールバック", 2)
    add_table(
        doc,
        ["ソース", "用途", "利用条件・制御"],
        [
            ["moomoo OpenD", "市場データ・業種・予備ニュース", "常時必要。ニュースは3.1秒以上の間隔、1銘柄最大100件。"],
            ["SEC EDGAR", "公式開示", "実在する連絡先を含むSEC_USER_AGENTが必要。1銘柄最大25件。"],
            ["Alpaca", "上位50銘柄ニュース", "API key/secret設定時に一括・ページング取得する。"],
            ["FMP", "企業プレスリリース・決算予定", "API key設定時に利用し、決算予定は既定45日先まで取得する。"],
        ],
        [1.3, 2.05, 3.1],
    )
    add_heading(doc, "19.4 評価ロジック", 2)
    add_table(
        doc,
        ["評価項目", "重み", "現行計算"],
        [
            ["ニュース材料", "15%", "直近7日。感情値×関連度×半減期3.5日の鮮度を集約。対象材料なしは中立値50。"],
            ["イベント継続性", "10%", "直近30日。同一event_codeの発生日数、平均符号付きスコア、強度で算出。対象なしは中立値50。"],
            ["出来高", "20%", "既存の市場特徴量を使用。"],
            ["需給・規模", "10%", "既存のfloat_scoreを使用。"],
            ["内部者・テクニカル・財務・ソーシャル・オプション", "45%", "既存の各スコアを合算。Alphaは0～100へ制限する。"],
            ["総合評価", "－", "Net = clamp(Alpha - Risk × 0.45)。Risk 75以上はHIGH_RISKを優先する。"],
        ],
        [2.15, 0.7, 3.6],
    )
    add_heading(doc, "19.5 Web画面・API", 2)
    add_table(
        doc,
        ["Method", "Path", "用途"],
        [
            ["GET", "/api/health", "稼働確認"],
            ["GET", "/api/scan-results?run_id={id}", "Top20と日単位の固定履歴"],
            ["GET", "/api/scan-targets", "検索・状態・並び順・ページ指定付きの全対象一覧"],
            ["GET", "/api/signals", "シグナル履歴と売買シグナルの統合一覧"],
            ["GET", "/api/market-news?hours=24", "重複集約、関連銘柄・業種、影響度、方向性を含むニュース"],
            ["GET", "/api/stocks/{stock_id}/detail", "評価内訳、価格履歴、ニュース・イベントを含む銘柄詳細"],
            ["POST", "/api/scan-targets/refresh", "市場更新、情報取得、再評価、同日履歴置換を含む再スキャン"],
        ],
        [0.8, 2.8, 2.85],
    )
    add_bullets(
        doc,
        [
            "起動時の既定画面は最新Top20とし、最新スキャンの新規追加銘柄へサマリーカードから遷移できる。",
            "ニュース画面は直近24時間を既定とし、同一見出し・URLを集約してポジティブ／ネガティブ／中立で絞り込む。",
            "外部ニュースURLは日本語翻訳を経由して開く。DB内の原URLは変更しない。",
            "API要求本文は65,536バイトを上限とし、入力値・hours（1～168）・ページ指定を検証する。",
        ],
    )
    add_heading(doc, "19.6 運用・設定", 2)
    add_bullets(
        doc,
        [
            "秘密情報は.envに保存し、配布物とGit管理から除外する。.env.exampleには値を含めない。",
            "情報取得一括処理は python scripts/run_information_pipeline.py、Webは python scripts/run_web.py で起動する。",
            "Windows定期実行は scripts/register_information_task.ps1 で15分間隔タスクを登録できる。",
            "moomoo-apiは10.8以上11未満を前提とし、OpenDニュースAPI非対応時は明示的なエラーを返す。",
            "V1.3.0時点の自動テストは61件合格。配布DBの整合性チェックはok。",
        ],
    )
    doc.save(output)
    return output


def update_database_design(source: Path) -> Path:
    output = source.with_name(source.name.replace("V1.1", "V1.3"))
    doc = Document(source)
    replace_in_headers(doc, "V1.1", "V1.3")
    metadata = doc.tables[0]
    metadata.cell(1, 1).text = "V1.3"
    metadata.cell(2, 1).text = "2026-07-29"
    metadata.cell(3, 1).text = "MVP Phase 1 - Information Fusion and Top20"

    doc.add_page_break()
    add_heading(doc, "附录 D. V1.3 実装反映（情報融合・日次履歴）", 1)
    add_callout(
        doc,
        "スキーマ優先順位",
        "本附录は app/schema.sql と app/schema_migrations.py の V1.3.0 実装に基づく。"
        "既存章または附录Cと異なる場合は、本附录および現行スキーマを優先する。",
    )
    add_heading(doc, "D.1 情報融合の関係モデル", 2)
    add_body(
        doc,
        "stock_master 1─N news_item / stock_master 1─N event_intelligence / "
        "stock_master 1─N score_daily / score_daily 1─N score_component。"
        "news_itemは取得済み記事、event_intelligenceは規則分類結果、score_dailyは日次集約値を保持する。",
    )
    add_heading(doc, "D.2 news_item（ニュース正規化・重複排除）", 2)
    add_table(
        doc,
        ["字段", "类型", "约束", "说明"],
        [
            ["news_id", "INTEGER", "PK", "ニュースID"],
            ["stock_id", "INTEGER", "FK / NOT NULL", "関連銘柄。同一記事を複数銘柄へ保存可能"],
            ["published_at", "TEXT", "NOT NULL", "公開日時（UTC ISO-8601）"],
            ["headline / summary", "TEXT", "headline NOT NULL", "見出しと要約"],
            ["source_name / source_url", "TEXT", "NULL可", "配信元と原URL"],
            ["dedupe_hash", "TEXT", "UNIQUE / NOT NULL", "stock_id・見出し・URL・公開日時から生成"],
            ["sentiment", "REAL", "-1～1", "方向性"],
            ["relevance_score", "REAL", "0～1", "銘柄との関連度"],
            ["created_at", "TEXT", "NOT NULL", "作成日時"],
        ],
        [1.55, 0.95, 1.45, 2.5],
    )
    doc.add_page_break()
    add_heading(doc, "D.3 score_daily / score_component 追加仕様", 2)
    add_table(
        doc,
        ["对象・字段", "类型", "约束", "说明"],
        [
            ["score_daily.news_score", "REAL", "NOT NULL DEFAULT 0", "直近7日のニュース評価（0～100）"],
            ["score_daily.event_continuity_score", "REAL", "NOT NULL DEFAULT 0", "直近30日のイベント継続性（0～100）"],
            ["score_daily.model_version", "TEXT", "NOT NULL", "情報融合後はinformation-fusion-v1"],
            ["score_component.NEWS", "行", "UPSERT", "raw、normalized、weight=0.15、points、説明を保存"],
            ["score_component.EVENT_CONTINUITY", "行", "UPSERT", "raw、normalized、weight=0.10、points、説明を保存"],
        ],
        [2.45, 0.9, 1.45, 1.65],
    )
    add_heading(doc, "D.4 scan_run_result 追加列", 2)
    add_table(
        doc,
        ["字段", "类型", "约束", "说明"],
        [
            ["industry", "TEXT", "NOT NULL DEFAULT '未分類'", "履歴表示用の業種スナップショット"],
            ["previous_close", "REAL", "NULL可", "直前取引日の終値"],
            ["price_change", "REAL", "NULL可", "price - previous_close"],
            ["price_change_pct", "REAL", "NULL可", "前日比率。previous_close=0の場合はNULL"],
        ],
        [1.7, 0.85, 1.8, 2.1],
    )
    add_heading(doc, "D.5 日次履歴の一意性", 2)
    add_bullets(
        doc,
        [
            "scan_run.scan_dateへ一意インデックス idx_scan_run_date_unique を設定し、1日1runを保証する。",
            "同一日に再スキャンした場合、旧scan_run_resultを先に削除し、旧scan_runを削除して最新結果を登録する。",
            "移行時に同一日付のrunが複数ある場合はMAX(run_id)だけを残し、子結果を先に削除する。",
            "scan_run_resultのindustryと前日比列は、stock_masterおよび過去stock_dailyから可能な範囲で補完する。",
        ],
    )
    doc.add_page_break()
    add_heading(doc, "D.6 主要インデックスと取得範囲", 2)
    add_table(
        doc,
        ["对象", "定义", "目的"],
        [
            ["news_item", "UNIQUE(dedupe_hash)", "同一銘柄内の記事重複を防止"],
            ["news_item", "idx_news_stock_published(stock_id, published_at DESC)", "7日評価と銘柄詳細を高速化"],
            ["event_intelligence", "idx_event_intel_stock_time(stock_id, available_time DESC)", "30日継続性集約を高速化"],
            ["scan_run", "UNIQUE idx_scan_run_date_unique(scan_date)", "日単位履歴を保証"],
            ["scan_run_result", "idx_scan_run_result_datetime(scan_datetime DESC, rank_no)", "Top20履歴取得を高速化"],
        ],
        [1.4, 3.45, 1.6],
    )
    add_heading(doc, "D.7 データ品質・時点整合性", 2)
    add_bullets(
        doc,
        [
            "ニュース評価はscore_date以前に公開された直近7日分だけを使用する。",
            "継続性評価はavailable_timeがscore_date以前の直近30日分だけを使用し、同日重複は発生日数へ重ねて数えない。",
            "関連銘柄不一致の記事は保存せず、source_urlが空の場合も見出し・公開日時を含むハッシュで重複排除する。",
            "外部取得失敗時も既存DBは保持し、provider別ステータスと最大10件のエラー概要を返す。",
            "過去画面はscan_run_resultのみを参照し、後日のscore_daily・stock_master変更を再結合しない。",
        ],
    )
    doc.save(output)
    return output


def update_sds(source: Path) -> Path:
    output = source.with_name(source.name.replace("V1.1", "V1.3"))
    doc = Document(source)
    doc.paragraphs[0].text = "AlphaHunter AI Software Design Specification V1.3"
    style_paragraph(doc.paragraphs[0], 18, True, HEADER)
    doc.paragraphs[1].text = "Master implementation baseline as of 2026-07-29."
    style_paragraph(doc.paragraphs[1], 10)

    doc.add_page_break()
    add_heading(doc, "V1.3 Implemented Baseline", 1)
    add_callout(
        doc,
        "Revision scope",
        "This section supersedes conflicting V1.1 runtime notes. It describes the V1.3.0 code, schema, configuration, and verified dashboard behavior.",
    )
    add_table(
        doc,
        ["Area", "Implemented behavior"],
        [
            ["Tradable universe", "OpenD US screener plus NASDAQ/NYSE/AMEX, delisting, NORMAL status, and suspension checks"],
            ["Information fusion", "Top-50 pre-news candidates; Alpaca and FMP primary sources; OpenD news fallback"],
            ["Event scoring", "Seven-day news score and 30-day event-continuity score persisted with information-fusion-v1"],
            ["Dashboard", "Top20 startup view, all-target and signal lists, stock detail, and grouped 24-hour market news"],
            ["History", "One immutable Top20 snapshot per scan date; same-day reruns replace the previous snapshot"],
            ["Operations", "OpenD auto-start, portable Windows launchers, and a schedulable information pipeline"],
            ["Verification", "61 automated tests passing and release database integrity reported as ok"],
        ],
        [1.55, 4.9],
    )
    add_heading(doc, "V1.3 Rescan Sequence", 2)
    add_bullets(
        doc,
        [
            "Ensure OpenD is listening; start the configured executable and wait up to 45 seconds when necessary.",
            "Refresh the US universe and deactivate securities that are OTC, delisted, suspended, or otherwise non-normal.",
            "Update scan targets and select the top 50 candidates using scores available before news fusion.",
            "Fetch Alpaca news and FMP releases/calendar; use OpenD news only when no primary provider succeeds.",
            "Normalize, relevance-filter, deduplicate, classify, and persist news and event intelligence.",
            "Recalculate candidate scores, replace any same-date scan, and persist the latest Top20 snapshot.",
        ],
    )
    add_heading(doc, "V1.3 Primary Runtime Files", 2)
    add_table(
        doc,
        ["File", "Responsibility"],
        [
            ["app/opend_process.py", "OpenD availability and controlled process startup"],
            ["app/market_data.py", "Tradability checks, market history, industries, and OpenD news"],
            ["app/news_providers.py", "Alpaca and FMP HTTP integrations"],
            ["app/news_intelligence.py", "Candidate selection, ingestion, classification, deduplication, and rescoring"],
            ["app/web_dashboard.py", "Top20 snapshots, list/detail payloads, market-news aggregation, and scan orchestration"],
            ["scripts/run_information_pipeline.py", "SEC plus candidate-information batch pipeline"],
            ["scripts/run_web.py", "Local static server and JSON API routing"],
            ["app/schema.sql / schema_migrations.py", "Authoritative schema and in-place migration/backfill rules"],
        ],
        [2.7, 3.75],
    )
    add_heading(doc, "V1.3 API Surface", 2)
    add_table(
        doc,
        ["Method", "Endpoint", "Purpose"],
        [
            ["GET", "/api/health", "Health check"],
            ["GET", "/api/scan-results", "Latest or selected daily Top20 snapshot"],
            ["GET", "/api/scan-targets", "Paged, filtered, sortable target universe"],
            ["GET", "/api/signals", "Unified signal-history and trade-signal list"],
            ["GET", "/api/market-news", "Grouped rolling news window, default 24 hours"],
            ["GET", "/api/stocks/{id}/detail", "Score breakdown, prices, news, and events"],
            ["POST", "/api/scan-targets/refresh", "Full market refresh, information fusion, rescoring, and snapshot"],
        ],
        [0.75, 2.75, 2.95],
    )
    add_heading(doc, "V1.3 Configuration and Constraints", 2)
    add_bullets(
        doc,
        [
            "Provider order defaults to alpaca,fmp,opend. Alpaca requires key and secret; FMP requires an API key.",
            "SEC synchronization requires an application name and real contact email in SEC_USER_AGENT.",
            "OpenD fallback is rate-limited to at least 3.1 seconds per request and retrieves at most 100 items per symbol.",
            "The default news candidate limit is 50, SEC filings per stock is 25, and the FMP earnings horizon is 45 days.",
            "Secrets remain in .env and are excluded from release archives. .env.example contains names and safe defaults only.",
            "The system is a research and signal-validation tool; it does not place trades or guarantee returns.",
        ],
    )
    doc.save(output)
    return output


def main() -> None:
    system, database, sds = source_documents()
    outputs = (
        update_system_design(system),
        update_database_design(database),
        update_sds(sds),
    )
    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
