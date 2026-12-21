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
