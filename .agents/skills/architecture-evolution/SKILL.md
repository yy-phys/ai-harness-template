---
name: architecture-evolution
description: 規模拡大や構造劣化の兆候（fitness 警告・共有領域肥大・verify:full 昇格頻発・検証遅延・スライス間ホットスポット）を検知したとき、生メトリクスと Git 履歴に基づきアーキテクチャを段階最適化する。
---

# Architecture Evolution（Core Skill・原則固定）

## 目的（Goal）
開発規模の変化に合わせてモジュール境界・データ所有権・検証構造を継続的に最適化し、複雑さの蓄積によるAI駆動開発の失速を防ぐ。

## 起動条件
- `python3 scripts/check_harness.py` の `fitness` ステージで `[WARN]`（または `[FAIL]`）が発生したとき
- マイルストーン・規模転換期（スライス数倍増など）の定期アーキテクチャ点検

## 最初に読む生素材（要約ではなく一次情報）
1. `python3 scripts/check_harness.py --only=fitness --all` の生出力
2. `.harness/metrics.jsonl`（存在時）— 検証所要時間、`verify:full` 昇格理由、失敗履歴
3. `git log --name-only -n 30` — 複数スライスの同時変更（ホットスポット）や中央ファイル集中度
4. 採用言語のネイティブ依存解析（循環依存・ファンイン/ファンアウト・未使用公開シンボル）
5. `docs/PRODUCT_SPEC.md` と `harness.config.json`（現在の境界・ドメイン不変条件・トリガー設定）

## スケールトリガー別の処方箋
| 観測された兆候 | 優先アクション |
| :--- | :--- |
| スライス内ファイル数 / 単一ファイル行数超過 | 責務単位でサブモジュール分割、または機能スライスを 2 つに分割 |
| `shared/`・`sharedDomainDir` の比率肥大 / 競合多発 | 中核ドメイン単位へサブ分割し、Write 所有権と単一更新入口を分離 |
| `verify:full` 昇格率が高い（共有レイアウト等への集中） | ナビゲーション・ルート定義をレジストリ／設定配列駆動にし、日常変更をスライスへ閉じる |
| 複数スライス同時変更ホットスポットが反復 | 専用オーケストレーションスライスまたは非同期イベント（Outbox 等）へ分離し、必要ならテーブル Write 所有権チェックを `scripts/project-checks/*` へ追加 |
| `verify:task` / `verify:full` の遅延 | ビルドステップの独立化（二重ビルド解消）、テストDB分離、E2E並列化、CIシャーディング、ネイティブキャッシュ・差分テスト高速化（Turborepo / Cargo / Vitest 等。`verify:full` ガードを安易に除外して緩めない） |
| 複数コンテキスト・モノレポへの規模拡大 | `harness.config.json` で `boundary.sliceDirs`（複数スライスルート）へ拡張し、合成層は `fitness.extraDirs` に行数監視を追加 |
| 業務複雑化・仕様とテストの乖離リスク増 | `harness.config.json` で `trace.enabled: true` を有効化 |

## 実行と境界（ラチェット原則）
- **自律実行可:** 公開契約・データスキーマ・横断不変条件を壊さない内部リファクタリング、スライス分割、重複抽出、検証高速化。
- **事前合意が必要:** Public API やデータモデルの破壊的変更、大規模な構成転換。実行前に `docs/decisions/NNNN-*.md`（10〜20行）で **背景（生数値）・案と代替案・影響範囲・戻し方** を提示して合意する。
- 複数スライスにまたがる大規模改修を一度に混ぜず、1変更＝1構造改善の最小単位で進める。
- スライス 10 超・チーム拡大フェーズでは、警告の形骸化を防ぐため `harness.config.json` で `fitness.failOnWarn: true`（または CI での段階的厳格化）の導入を検討する。

## 完了条件（Check）
1. 対象となった `fitness` 警告・遅延・ホットスポットが改善または解消されている。
2. `verify:full` が終了コード `0` で通過している。
3. 変更前後の**生数値比較**（例: スライス最大行数、共有比率、昇格率、`verify:task` / `verify:full` 所要秒数）を報告に含める。
4. 構造変更が `10-project-config.md` や `harness.config.json` に及んだ場合は `python3 scripts/sync_ai_rules.py` を実行済み。
