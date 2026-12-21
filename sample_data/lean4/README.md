# Lean 4 の証明項から参照グラフを生成する

[Examples.lean](Examples.lean) で自然数の加算の交換法則を帰納法で証明し、倍数に関する定理からその補題を使う。Lean 4.19.0 と Lake、Python 3 と NetworkX 3.7 を使用する。公開済みのグラフや Mathlib は不要。

リポジトリ直下で実行する。

```sh
python3 sample_data/lean4/generate.py
python3 sample_data/lean4/check.py
```

[Extractor.lean](Extractor.lean) はコンパイルしたモジュールを読み、定理の証明項に出現する定数のうち定理だけを辿る。A → B は A の証明が B を直接参照することを表す。同じ参照は一度だけ数える。定理の型だけにある参照、定義の内部、公理、タクティクの実行順は対象外。自然言語で書いた証明のステップとは一致しない。

| 標本 | 定理 | 直接参照 | 最長経路の辺数 | 推移簡約後の辺数 |
|---|---:|---:|---:|---:|
| [最短距離 2 以内](proof-depth-2.graphml) | 10 | 17 | 5 | 13 |
| [最短距離 4 以内](proof-depth-4.graphml) | 12 | 25 | 6 | 14 |

hops は起点からの最短距離、layer は標本内での依存順の層。選んだ定理間の参照をすべて残すため、経路の長さは最短距離の上限を超えうる。module は宣言元、namespace は名前の最後のドットより前の部分。

同じ Lean バージョンの別の Lake プロジェクトを対象にする例。指定したモジュールをビルドするため、信頼できるプロジェクトで実行する。

```sh
python3 sample_data/lean4/generate.py --project sample_data/lean4 --module Examples \
  --root Sample.Addition.commute --depth 2 --out /tmp/lean-addition
```

## アプリで確認するポイント

- 大きい方の標本を読み込み、Sample.main が使う補題を尋ねる。直接は Sample.Double.reverseSum と Sample.Addition.commute の 2 件、間接も含めると起点を除く 11 件。
- 依存順の層を計算し描画する。analysis_dag が保存した dag_layer で layout_multipartite を実行し、visualization_generate で表示する。最長経路は 6 辺、層は 7 列。
- 推移簡約を別のネットワークとして作り、切り替えて比較する。到達できる定理は同じでも、直接参照数は変化する。

[以前の公開データによる比較](historical/README.md) は過去の記録。現在の生成器は使用しない。

## ブラウザでの検証（2026-12-21）

![依存順に並べた 12 定理](dependency-layers.png)

Docker の CoVAGraph と LM Studio の google/gemma-4-e4b（コンテキスト 32,768）で検証した。各回とも新しいチャットに proof-depth-4.graphml をアップロードした。ラベルは画面の Labels で有効にした。

| 発話の種類 | 再検証の結果 | モデル呼び出し回数 | 入力トークン合計 | 出力トークン合計 |
|---|---|---:|---:|---:|
| 日常語 | 起点を除く 11 件と回答 | 6 | 55,771 | 2,309 |
| 目的を指定 | 依存順に 7 列で描画 | 5 | 47,153 | 1,502 |
| ツールを指定 | 最長経路 6 辺と回答し 7 列で描画 | 3 | 24,005 | 1,256 |

使用した発話は順に次の通り。

1. これは定理から使った補題へ矢印を引いた図です。Sample.main が直接・間接に使う補題は全部でいくつ？初心者向けに説明して。
2. 定理から参照先への依存関係を、依存順の層に並べて描画してください。
3. analysis_dag で DAG 判定し最長経路の辺数を報告。dag_layer を subset_attribute にして layout_multipartite、最後に visualization_generate を実行。

トークン数は llm_usages の agent_turn のみを集計した。1 回の入力上限と複数回の合計は異なる。各発話は修正前後で 1 回ずつの動作確認で、利用者の習熟度別の成功率は推定できない。

- 初回の日常語の試行では検証中のコード整形で API が再起動し、セッション失効で 2 回失敗した。再接続の分岐は模擬セッションでテストした。再検証中に再起動は行っていない。再検証では limit=0 を実行前に拒否し、モデルが 12 に訂正した。履歴の失敗数にはこの拒否も含む。
- 目的を指定した初回は 6 回で描画した。再検証では analysis_dag → layout_multipartite → visualization_generate の順で実行した。
- ツールを指定した初回は同じネットワークへの切り替えを繰り返し、9 回、入力 90,566、出力 2,795。指定名の事前提示などを加えた再検証ではツール探索と切り替えはともに 0 回だった。
- 別途 MCP を直接実行し、到達件数が 11、上限 3 なら省略 8 件であることと、推移簡約が全 12 ノードを維持して 25 辺から 14 辺の子ネットワークを作ることを確認した。
