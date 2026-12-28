---
name: web-ui-quality
description: harness.config.json の profile に "web-ui" を含むプロジェクト（単一・配列の両方）での UI 設計・実装・実ブラウザ E2E（Python Playwright 推奨）・視覚品質の2周目点検、および非 UI 構成から "web-ui" を追加・昇格する際の品質基準を規定する。
---

# Web UI Quality（Core Skill・原則固定）

## 適用対象
- `harness.config.json` の `profile` に `"web-ui"` を含むプロジェクト（単一文字列・配列の両方）での UI 設計・実装・改修・検証
- `"backend-api"` / `"cli-tool"` 構成へ管理画面等の UI を追加し `"web-ui"` へ昇格するとき

## デザイン規範（`DESIGN.md`）と UI ガードレール
- **初回策定:** `DESIGN.md`（7セクション）は、特段の指定がなければ `https://github.com/voltagent/awesome-design-md` から定番の単一系統に偏らず、異なるカテゴリ・視覚方向性の具体的なリファレンス候補（2〜3案）を対象プロダクトの性格との適合理由付きで提案して合意し、ブランド模倣を避けつつ構造・余白リズム・階層・Do/Don't の具体度をベースに自アプリ向けの色・文言へ調整して作成する（オフライン環境のみ同等具体度と具体的な禁止パターン〔`Don't`〕で直接作成）。
- **共有 UI とトークン強制:** 基礎コントロール（非表示のフォーム項目 `<input type="hidden">` 等を除く）・デザイントークン・共通レイアウトのみ共有 UI へ集約する。コンポーネント指向の UI フレームワークを採用する場合も、共有 UI 部品の内部実装で Web 標準要素とデザイントークンをラップして統一する。Linter または `scripts/project-checks/*`（負の回帰テスト併設）で、各機能スライスから共有 UI コンポーネントがある基礎コントロール（ボタン・入力欄・モーダル等）を直接生 HTML 記述することと、デザイントークンを介さない直接の色指定（`#hex` / `rgb()` 等）を禁止する。1機能固有の複合 UI は対象スライス内へ置く。
- **Web 標準の活用（任意）:** `modern-web-guidance` は利用可能な環境でプラグイン／Skill として任意に参照できる。参照可能時は UI 実装・改修前に確認し、採用するフロントエンド FW や CSS 手法とは独立に、独自 JS 再実装よりも対象ブラウザ対応基準（Web Platform Baseline の目標範囲）内の Web 標準 HTML/CSS プリミティブ（`<dialog>`・Popover・フォーム等）を優先する。標準要素だけでは要件・アクセシビリティを満たせない複合ウィジェットでは、アクセシブルな UI コンポーネントライブラリ／ヘッドレス UI を共有 UI 部品経由で利用してよい。

## 実ブラウザ E2E の下限
- **標準推奨:** **Python Playwright（`pytest` + `pytest-playwright` + `axe-playwright-python`）**（外部入口からブラウザ経由で検証する独立した基盤であり、アプリ本体の言語・フレームワーク選定を制約しない。採用スタックに応じて `harness.config.json` で他ツールへ差替可）。
- **必須検証項目:**
  1. 主要導線・永続化・ネイティブ HTML/CSS UI を **Desktop / Mobile 2ビューポート** で実ブラウザ検証する（複数画面・ビューを持つアプリでは主要画面の URL 遷移・ブラウザ履歴〔戻る/進む〕・リロード後の状態維持も検証する）。
  2. 可視の主要コントロールを `force=True` や `first()` のような決め打ち回避、固定時間待機（`wait_for_timeout` 等）を使わず、アクセシビリティ基準ロケータ（`get_by_role` / `get_by_label` 等）で一意に操作する。
  3. 未処理例外・コンソールエラー・想定外の 4xx/5xx 応答（異常系テストで明示検証する 4xx を除く）を失敗検知し、実行時アクセシビリティ監査（`critical` / `serious` 0件）を通す。
  4. スモーク E2E で基礎セキュリティヘッダ（`X-Content-Type-Options: nosniff`・`X-Frame-Options` または CSP `frame-ancestors`、認証あり時は Cookie の `HttpOnly` / `SameSite`）を検証する。
  5. **マルチテーマ（Light/Dark 等）対応時:** 全テーマでスクリーンショット取得（例: `python3 scripts/capture_screenshots.py`）と切替後の計算済みスタイル（`getComputedStyle`）変化を検証する。
  6. **動的描画（Canvas / SVG 等）:** 要素存在だけでなく実描画（非空ピクセルや幾何要素）を検証する。

## 視覚品質の2周目点検（機能・E2E 通過後の見た目改善）
- 1周目で機能・E2E・アクセシビリティ監査を通した後、Desktop / Mobile（および全テーマ）の実スクリーンショットを生素材として確認し、情報階層・視線誘導・余白リズム・タイポグラフィ・`DESIGN.md` トーン整合・操作フィードバックを引き上げる2周目を行う。
- 画面追加・レイアウト変更・スタイル改修など見た目に影響する変更後（文言の誤字修正のみは除く）は、`.agents/skills/independent-evaluate/SKILL.md` で実装文脈を切り離して評価する。

## 非 UI 構成からの昇格手順（`"web-ui"` の追加）
1. `harness.config.json` の `profile` を `"web-ui"` へ変更（または配列へ `"web-ui"` を追加）し、`.ai-rules/10-project-config.md` の Web 標準・UI セクションを確定する。
2. `awesome-design-md` 等から `DESIGN.md` を作成し、`sharedUiDir`・UI ガードレール（負の回帰テスト付き）・上記基準の実ブラウザ E2E 基盤を追加する。
3. `python3 scripts/sync_ai_rules.py` → `python3 scripts/check_harness.py` → `python3 scripts/verify_full.py` の全通過を確認する。
