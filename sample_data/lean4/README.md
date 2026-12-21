# Lean 4 の定理参照を CoVAGraph で読む

[Lean Graph の公開例](https://github.com/patrik-cihal/lean-graph/blob/12fe82c12a41a827265bac725351cade3511d28a/static/fermatLastTheoremFour.json)から、フェルマーの最終定理の指数 4 の場合を扱う。Python 3 と NetworkX 3.7 で次を実行すると同梱の GraphML を再生成できる。

```sh
python3 sample_data/lean4/generate.py
```

[DependencyExtractor.lean](https://github.com/patrik-cihal/lean-graph/blob/12fe82c12a41a827265bac725351cade3511d28a/static/DependencyExtractor.lean) 形式の別の JSON には、たとえば次のように起点と出力先を指定する。

```sh
python3 sample_data/lean4/generate.py --source local.json --root Nat.add_assoc --depth 2 --out /tmp/lean-sample
```

入力にある Theorem 同士の直接参照だけを使う。A → B は A が B を使う向き。末端は標本内で参照先がないことを表す。namespace は名前の最後のドットまでの部分で、モジュール名や数学分野とは限らない。元の JSON にモジュール情報はない。証明項の各ステップやタクティクの実行順は復元しない。

## 画面での比較

GraphML を新規チャットにアップロードし、「layer 属性で multipartite レイアウトを適用して描画して」と依頼する。次に「入次数中心性を計算してノードの大きさに、namespace を色に割り当てて」と依頼する。

| 起点からの最短距離 hops | 定理 | 辺 | layer の数 | 最大列 | 推移簡約後の辺 |
|---|---:|---:|---:|---:|---:|
| [2 以内](lean-depth-2.graphml) | 48 | 180 | 7 | 20 | 149 |
| [4 以内](lean-depth-4.graphml) | 406 | 1,372 | 14 | 99 | 1,007 |

[406 件の初期表示](screens/medium.png)では中央に辺が集中する。[層別表示](screens/medium-layer.png)では依存方向が揃うが、56 種の名前空間を一度に色分けすると凡例が左の列に重なる。この比較ではブラウザでアップロードし、バックエンドの MCP クライアントから配置、入次数中心性、色、サイズ、描画を実行し、描画結果を検証用チャットに反映した。

## NetworkX での検証

両方を read_graphml で読み戻し、有向非巡回性、全頂点の最短距離、全辺の始点より終点の layer が大きいことを確認した。406 件では hops で並べると同じ列か手前に向かう辺が 842 本ある。最短距離 4 以内でも、頂点間の辺をすべて残すため最長経路は 13 辺になる。

- Eq.symm を直接使う定理は 84 件、間接利用も含めると 185 件。入次数の次点は congrArg の 81 件、Eq.trans の 75 件。汎用補題の利用頻度を示すため、証明固有の補題を探すときは Fermat42 名前空間の 9 件を強調するとよい。
- 例として fermatLastTheoremFour → not_fermat_42 → Fermat42.exists_pos_odd_minimal → Fermat42.neg_of_minimal → Eq.symm を辿れる。
- 無向化して Louvain 法（seed=42）を適用すると 14 群。最大群 75 件のうち Mathlib.Tactic.Ring が 34 件。計算手続きに由来するまとまりもあるため、分野の分類には別途モジュール情報が必要になる。
- 推移簡約は到達関係を保つ一方で直接参照を 365 本隠す。元の入次数を維持して表示だけ切り替え、選択した定理の直接参照を復元できるとよい。

## 48 件での操作記録と改善案

[初期表示](screens/small.png) → [チャットによる層別配置と属性の反映](screens/small-layer.png) → [Labels をオンにした広い画面](screens/labels.png)。ローカルの Gemma 4 E4B は 8,192 トークンでは入力上限に達した。32,768 に広げて再試行し、途中で無関係なグループ分析の引数エラーも出たが、層別配置と入次数によるサイズ変更を画面で確認した。

優先したいのは選択した定理の参照先・参照元を方向別に段数指定して強調する操作と、凡例を折り畳む操作。次にトポロジカル世代をアプリ内で計算できれば、層属性のない DAG にも同じ手順が使える。さらに Sugiyama 法のように列内の順序を交差が減るよう調整すると、中央の列をまたぐ参照を追いやすくなる。効果は同じ標本と画面幅で辺の交差数とラベルの重なりを比較して確かめたい。
