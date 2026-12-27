---
name: harness-evolution
description: 実行メトリクス（.harness/metrics.jsonl）や学習メモ（20-project-mutable.md）から再発する失敗を機械チェックへ自律昇格させ、モデル進化や構成変化で不要になったルール・チェック・Temporary Skill を定期削除する。
---

# Harness Evolution（Core Skill・原則固定）

## 目的
ハーネスを「足し算だけの重荷」にせず、**再発失敗の機械化（昇格）**と**不要ルールの定期削除**の両輪で常に軽く高精度に保ち続ける。

## 起動条件
- `.harness/metrics.jsonl` で同一の失敗ステップ・ステージが反復したとき
- `.ai-rules/20-project-mutable.md` が警告閾値 35 行を超えたとき（上限 50 行）
- `.agents/skills/` の総数が警告閾値 10 個を超えたとき
- AIモデルの更新時、主要依存・FW更新時、またはマイルストーンごとの定期監査

## 最初に読む生素材（要約ではなく一次情報）
1. `.harness/metrics.jsonl`（存在時）— 失敗頻度、失敗ステージ/ステップ、所要時間、`harness-allow` 件数
2. `.ai-rules/20-project-mutable.md` — 記録済みの罠・回避策
3. `harness.config.json`（`customChecks`・`verify`・`fitness`・`trace`）と `scripts/project-checks/*`
4. `.agents/skills/` 配下の全 Skill と区分（Core / Project / Temporary）

## Track A: 自律昇格（制約の追加・強化は事前停止不要）
> プロンプト（文章ルール）は保証ではない。再現性ある失敗は機械チェックへ昇格させ、機械判定できない曖昧な文章ルールは増やさない。
1. 2回以上再発する失敗・機械判定できる規約を特定する。
2. **言語ネイティブ Linter / コンパイラ / テストランナー設定**を第一選択にする（ルールを追加・変更した場合も、意図的違反フィクスチャを失敗させる**負の回帰テスト 1〜2 件**を併設し、設定上書きによるサイレント無効化を防ぐ）。
3. ネイティブ機構で見ない層（テンプレート・CSSトークン・認可ラッパー・コード系マイグレーション・Write所有権等）のみ `scripts/project-checks/<name>.py`（または採用言語ネイティブ）を追加して `harness.config.json` の `customChecks` へ登録する。コメント・文字列リテラル・自然文での誤検知や書式差でのすり抜けを避ける実装を選び（構文や依存を扱う場合は標準パーサ／AST の利用が有効）、未登録対象を拒否したうえで、誤検知・すり抜け双方を確認する**最小単体テスト（1〜2件）**を併設する。
4. 機械化できた項目を `.ai-rules/20-project-mutable.md` から削除（卒業）し、`python3 scripts/sync_ai_rules.py` を実行する。
5. 繰り返し発生する専門ワークフローは **Project Skill**（`.agents/skills/<name>/SKILL.md`）へ、移行期間中だけの手順は卒業条件付きの **Temporary Skill** へ切り出す（総数上限目安: 10個以内）。

## Track B: 不要ルールの定期削除
- **モデル更新時の監査:** AI モデルの更新時は、旧モデル向けに書かれた手順レシピ・過剰な検証指示・不要な足場を直近メトリクスと実検証に基づいて監査し、削除候補を洗い出す。
- **自律削除可:**
  - モデル進化や構成変更で再現しなくなった `20-project-mutable.md` の古いメモ
  - 卒業条件を満たした **Temporary Skill** や、陳腐化・統合可能な **Project Skill**
  - 不要になった `harness-allow` 例外コメント
- **人間承認が必要（制約の削除・緩和）:**
  - 既存の `scripts/project-checks/*`、`customChecks`、Linter ルール、CI ゲートの**削除・緩和**
  - Core Rules / Core Skills の改訂（モデル進化で足場を削る場合を含む）
  - 削除・緩和を提案するときは、**対象ルールが不要である根拠（生メトリクス・検証結果）・影響・戻し方**を提示する。

## Track C: ハーネス本体の現場最適化（人間承認が必要）
- `.ai-rules/20-project-mutable.md` での回避が反復するような、ハーネス本体（`scripts/harness/*`・`00`・Core Skills・`harness.config.json`）に起因する現場特有の誤検知・摩擦・抜け漏れは、回避策を積み上げ続けず、人間承認のうえハーネス本体自体を現場向けに最適化し、`scripts/tests/` も更新して全通過させる。
- 承認依頼時はハード停止基準に従い、**生根拠・案と代替案（現状維持案を含む）・影響範囲・戻し方**を提示する。

## 完了条件
1. `python3 -m unittest discover -s scripts/tests -p "test_*.py" -v` が終了コード `0` で通過。
2. `scripts/project-checks/*` を追加・変更した場合、その最小単体テストが通過。
3. `python3 scripts/check_harness.py --all` が終了コード `0` で通過。
4. 昇格した項目・卒業削除したメモ/Skill・人間承認待ちの緩和候補を簡潔に一覧報告する。
