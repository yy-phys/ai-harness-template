---
name: web-ui-quality
description: profile が "web-ui" のプロジェクトでの UI 設計・実装・実ブラウザ E2E（Python Playwright 推奨）・視覚品質 Second Round、および backend-api / cli-tool から web-ui へ昇格する際の品質基準を規定する。
---

# Web UI Quality（Core Skill・原則固定）

## 適用対象
- `harness.config.json` の `"profile": "web-ui"` の UI 設計・実装・改修・検証
- `"backend-api"` / `"cli-tool"` から管理画面等の UI を追加し `"web-ui"` へ昇格するとき
- 非 UI プロファイルで UI 作業を行わない間は本 Skill を読み込まない（常時コンテキスト消費なし）。

## デザイン規範（`DESIGN.md`）と UI ガードレール
- **初回策定:** `DESIGN.md`（7セクション）は、特段の指定がなければ `https://github.com/voltagent/awesome-design-md` からアプリの性格に合う具体的なリファレンス候補（1〜2案）を提案して合意し、ブランド模倣を避けつつ構造・余白リズム・階層・Do/Don't の具体度をベースに自アプリ向けの色・文言へ調整して作成する（オフライン環境のみ同等具体度と明示的 Anti-pattern で直接作成）。
- **共有UIとトークン強制:** 基礎可視コントロール（`<input type="hidden">` 等の非可視配線要素を除く）・デザイントークン・共通レイアウトのみ共有UIへ集約し、Linter または `scripts/project-checks/*`（負の回帰テスト併設）で生HTML要素直書き・生色値混入を禁止する。1機能固有の複合UIは対象スライス内へ置く。
- **Web 標準ファースト（任意オプトイン）:** `modern-web-guidance` は Antigravity / Claude Code 等のプラグインや Skill として任意導入する形を標準とする（CLI 監査はオプトイン）。利用可能時は UI 実装・改修前に参照し、Baseline ターゲット内でネイティブ HTML/CSS（`<dialog>`・Popover・フォーム等）を優先する。

## 実ブラウザ E2E の下限（Node.js 不要構成を標準推奨）
- **標準推奨:** **Python Playwright（`pytest` + `pytest-playwright` + `axe-playwright-python`）**（ブラウザドライバ同梱で Node.js / `package.json` 不要。採用スタックに応じて `harness.config.json` で他ツールへ差替可）。
- **必須検証項目:**
  1. 主要導線・永続化・ネイティブ HTML/CSS UI を **Desktop / Mobile 2ビューポート** で実ブラウザ検証する。
  2. 可視の主要コントロールを曖昧回避や固定時間待機なしでアクセシビリティ基準ロケータ（`get_by_role` / `get_by_label` 等）で操作する。
  3. 未処理例外・意図しないコンソールエラー・意図しない 5xx 応答（明示許容した 4xx 異常系除く）を失敗検知し、実行時アクセシビリティ監査（`critical` / `serious` 0件）を通す。
  4. スモーク E2E で基礎セキュリティヘッダ（`X-Content-Type-Options: nosniff`・`X-Frame-Options` または CSP `frame-ancestors`、認証あり時は Cookie の `HttpOnly` / `SameSite`）を検証する。
  5. **マルチテーマ（Light/Dark 等）対応時:** 全テーマでスクリーンショット取得（例: `python3 scripts/capture_screenshots.py`）と切替後の計算済みスタイル（`getComputedStyle`）変化を検証する。
  6. **動的描画（Canvas / SVG 等）:** 要素存在だけでなく実描画（非空ピクセルや幾何要素）を検証する。

## UI Second Round（視覚品質の引き上げ）
- 1周目で機能・E2E・a11y を通した後、Desktop / Mobile（および全テーマ）の実スクリーンショットを生素材として確認し、情報階層・視線誘導・余白リズム・タイポグラフィ・`DESIGN.md` トーン整合・操作フィードバックを引き上げる 2 周目を行う。
- 大きな UI 改修後は `.agents/skills/independent-evaluate/SKILL.md` で実装文脈から切り離して評価する。

## 非 UI プロファイルからの昇格手順（`backend-api` / `cli-tool` → `web-ui`）
1. `harness.config.json` の `"profile"` を `"web-ui"` へ変更し、`.ai-rules/10-project-config.md` の Web 標準・UI セクションを確定する。
2. `awesome-design-md` 等から `DESIGN.md` を作成し、`sharedUiDir`・UI ガードレール（負の回帰テスト付き）・実ブラウザ E2E 基盤（推奨: `pytest-playwright` + `axe-playwright-python`）を追加する。
3. `python3 scripts/sync_ai_rules.py` → `python3 scripts/check_harness.py` → `python3 scripts/verify_full.py` の全通過を確認する。
