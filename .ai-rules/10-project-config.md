<!-- INIT_REQUIRED -->
# プロジェクト設定（Project Configuration）

> 本ファイルはプロジェクト固有の確定設定を定義する。制約の追加・強化は自律反映（Review Surface で可視化）できるが、技術スタック変更・制約緩和・CIゲート変更は `00` に従い「変更理由・影響範囲・戻し方」を事前合意のうえ更新する。変更後は `python3 scripts/sync_ai_rules.py` で `AGENTS.md` へ同期する。

## 環境・プロファイル・依存
- **プロファイル（`web-ui` / `backend-api` / `cli-tool`、複合構成時は配列指定可）:** {{PROJECT_PROFILE}}
- **技術スタック:** {{TECH_STACK}}
- **使用AIエージェント:** {{AI_AGENT}}
- **依存管理・タスクランナー:** {{PACKAGE_MANAGER_AND_PINNED_VERSIONS}}

## ディレクトリ・境界・仕様
- **スライス配置先（`boundary.sliceDir` / `sliceDirs` / `slicePathPatterns`）:** {{SLICE_DIR}}
- **Public API・境界強制方針（言語ネイティブ機構＋`boundary.publicApiFiles`）:** {{PUBLIC_API_AND_BOUNDARY_GUARD}}
- **共有ドメイン領域:** {{SHARED_DOMAIN_DIR}}
- **共有UI・デザイントークン領域（`backend-api` / `cli-tool` は `該当なし`）:** {{SHARED_UI_AND_THEME_DIR}}
- **共有UIカタログ（`backend-api` / `cli-tool` は `該当なし`）:** {{SHARED_UI_CATALOG_PATH}}
- **Skills 配置先（標準）:** `.agents/skills/`（Core 4本＋Project/Temporary Skills、総数目安5〜10個以内）
- **編集禁止領域:** {{READONLY_PATHS}}

## Web標準・UIガードレール（`web-ui` のみ。`backend-api` / `cli-tool` は `該当なし`）
- **対象ブラウザ対応基準（Web Platform Baseline 目標範囲）:** {{BASELINE_TARGET}}
- **Web標準ガイド・監査ポリシー（任意オプトイン: Antigravity / Claude Code 等でプラグイン・Skill として導入。CLI 監査は任意、`不要時は 該当なし`）:** {{WEB_STANDARDS_TOOLING_AND_AUDIT}}
- **UIガードレール（可視コントロールの生HTML禁止・トークン強制）:** {{UI_GUARDRAIL_LINTER_RULES}}
- **外部アセット / CDN ポリシー（例: 外部CDN禁止・ローカル同梱のみ / 許可ドメイン限定）:** {{EXTERNAL_ASSET_CDN_POLICY}}

## テスト・外部境界E2E構成
- **テスト・E2Eツールと配置先（`web-ui` 標準推奨: Python Playwright `pytest-playwright` + `axe-playwright-python`）:** {{TEST_AND_E2E_TOOLS_AND_PATHS}}
- **E2E共通ヘルパー／監視方針:** {{E2E_COMMON_HELPER_PATH_AND_POLICY}}
- **E2E除外スライス（純粋ドメイン/内部専用のみ）:** {{E2E_EXEMPT_SLICES_OR_NONE}}
- **テスト環境分離・デバッグ（テスト用DB・サーバ自動起動・トレース・並列化方針）:** {{E2E_ENV_ISOLATION_AND_TRACE_POLICY}}

## 検証コマンド（Python 3 標準ライブラリのみ・単一プロセス直列ランナー）
- 各ステップの実コマンドは `harness.config.json` の `verify` を唯一の真実とする（確認は `--dry-run`、変更面分類は `--review-surface`）。
- `check:harness`: `python3 scripts/check_harness.py`（部分: `--only=<stage>`、全件: `--all`、構造適性のみ: `--only=fitness`）
- `verify:task`: `python3 scripts/verify_task.py [slice | --changed]` ／ `verify:full`: `python3 scripts/verify_full.py`

## 運用・安全境界
- **認可・テナント境界ガード（単一ユーザー／認証なし時は `該当なし`）:** {{AUTH_AND_TENANT_GUARD_POLICY}}
- **事前承認が必要な操作:** {{PRE_APPROVAL_OPERATIONS}}
- **許可ローカルDBコマンド:** {{ALLOWED_LOCAL_DB_COMMANDS}}
- **Git運用:** {{GIT_POLICY}}
- **エラー形式・設計方針（推奨デフォルト: 振る舞いを持たない型付きデータ・純粋関数・薄い I/O 層の分離、不変更新、不正状態を型で表現不可能に、外部境界でスキーマ検証し内部は型を信頼、中核状態遷移は単一の更新入口へ集約）:** {{ERROR_FORMAT_AND_PROJECT_POLICY}}
