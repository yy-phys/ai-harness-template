---
name: independent-evaluate
description: 実装文脈から切り離した独立 Evaluator（Outside Judge）として、SPEC・DESIGN・git diff・テスト実行結果・実ブラウザのスクリーンショットという生素材のみから品質・仕様整合・UI Second Round 改善点を厳格に評価する。
---

# Independent Evaluate（Core Skill・原則固定）

## 目的（Goal）
実装者の自己採点バイアスを排除し、客観的な生素材だけから不具合・仕様漏れ・Oracle Drift・構造劣化・UI品質の伸びしろを検出する。

## 起動条件
- 大きな機能スライスや複数ファイルを跨ぐ変更の完成時
- アーキテクチャ改修後・認証/認可/DB変更後・リリース前
- UI 変更で 1 周目（機能・E2E）通過後の **Second Round（視覚品質引き上げ）** 評価時
- **標準実行順序:** `verify:task --changed`（または `verify:full`）→ `e2e:screenshots`（UI変更時）→ Fresh Boot Smoke（起動/認証/DB/環境変更時）→ 本 Skill 実行（全生素材を一括投入）。

## 原則（Outside Validation）
- 実装者の「問題なく動いています」「確認済みです」という**自己報告は根拠にしない**。
- サブエージェントが使える環境では、必ず**実装文脈を持たない別コンテキスト**で本 Skill を実行する。単体エージェント環境でも、実装過程の言い訳・思考履歴を評価根拠から除外し、下記の生素材のみから判断する。

## 評価対象の生素材
1. 仕様・規範: 対象スライスの `SPEC.md`、`docs/PRODUCT_SPEC.md`、`DESIGN.md`（UI変更時）
2. 変更内容: `git diff`（必要に応じて `git diff <base>...HEAD`）と `node scripts/verify-task.mjs --review-surface`
3. 検証結果: `check:harness`・静的検証・単体/結合テスト・E2E の**実際の実行出力**
4. 視覚・実行時証跡（UI変更時）: Desktop / Mobile の実スクリーンショット（マルチテーマ対応時は全テーマ網羅）、a11y（axe-core）結果、コンソール/ネットワークエラーログ、動的描画（Canvas/SVG 等）の実描画結果
5. 素起動証跡（起動・認証・DB・環境設定変更時）: テスト用環境変数なしで `README.md` 手順どおり起動した Fresh Boot Smoke（`/healthz`＋トップ/ログイン到達）結果

## 多角評価軸（Depth & Range）
1. **仕様・境界・Oracle Drift:** `SPEC.md` の受け入れ基準と主要異常系が実装・テストで実際に観測可能か。仕様変更なしに既存テストの期待値を弱めていないか。
2. **アーキテクチャ境界:** スライス内部実装への不正参照、共有領域の安易な肥大、単一更新入口のバイパスがないか。
3. **セキュリティ・信頼性・例外:** 認可/テナント境界漏れ、PII ログ出力、未処理エラーの握りつぶし、`harness-allow` の乱用や不要残存がないか。起動・認証・DB・環境設定変更時はテスト用環境変数なしの素起動（Fresh Boot Smoke）でも動作するか。
4. **UI Second Round（UI変更時）:** 「崩れていない」だけで合格にせず、**情報階層・視線誘導・余白リズム・タイポグラフィ・`DESIGN.md` トーン整合・操作フィードバック**の観点で品質を引き上げる具体的改善点があるか。マルチテーマ対応時は全テーマのスクリーンショット網羅と `getComputedStyle` 切替変化、Canvas/SVG 等の動的描画がある場合は実描画も確認する。

## 出力形式と収束ルール
- 総合判定: **`PASS`** または **`NEEDS_FIX`**
- 指摘一覧（`NEEDS_FIX` 時のみ、重要度順）:
  - `[blocker | polish]` 対象ファイル/行（または画面/ビューポート）
  - 観測した事実（生素材の根拠）
  - 期待状態 / 具体的な修正方向
- 修正と再評価のループは**最大 2 ラウンド**で収束させる。2 ラウンド後も `blocker` が残る場合は無限ループせず、残課題と選択肢を提示して人間へ判断を委ねる。`NEEDS_FIX` を修正して収束した際、再発しうる原因は `.ai-rules/20-project-mutable.md` へ 1〜3 行記録するか `scripts/project-checks/*` / Linter へ機械化昇格する。
