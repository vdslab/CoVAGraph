# 0074. グラフの計算は NetworkX（nx-cugraph）に統一する

- **状態**: 採用
- **日付**: 2026-12-16
- **関連**: [0033](./0033-forceatlas2-iteration-budget.md)、[0059](./0059-optional-gpu-backend.md)、[0073](./0073-pack-forceatlas2.md)

## 背景

分析とレイアウトは NetworkX を呼ぶ構成だが、CPU の ForceAtlas2 だけは、NetworkX の
実装を写して行ごとに分割した自作版を512ノード以上で使っていた。使うメモリを抑える
ためである。GPU を使えるようになり（0059）、速い別ライブラリや自作の GPU 実装も候補に
なったが、計算の経路が増えるほど実装とテストが複雑になる。

## 決定

1. グラフの分析とレイアウトの座標計算は、NetworkX の関数を呼ぶ。GPU では nx-cugraph に
   回し、nx-cugraph にない計算は CPU の NetworkX で行う。
2. NetworkX にあるアルゴリズムを自作しない。別のグラフライブラリも加えない。
3. 自作の ForceAtlas2 を削除し、`nx.forceatlas2_layout` に統一する。
4. NetworkX にない処理は自前で持つ。重なり除去、連結成分の詰め込み、`layout_quality` の
   指標、パラメータの調整、エッジの間引きがこれに当たる。

## 根拠

自作版と NetworkX を macOS の CPU で比べた。20反復の座標の照合値は、4つの大きさの
すべてで一致した。

| ノード数 | 自作版 | NetworkX | NetworkX が追加で使うメモリ |
|---|---|---|---|
| 600 | 8 ms/反復 | 11 ms/反復 | 20 MB |
| 1,500 | 46 ms/反復 | 60 ms/反復 | 104 MB |
| 3,000 | 155 ms/反復 | 210 ms/反復 | 413 MB |
| 5,000 | 437 ms/反復 | 596 ms/反復 | 1,084 MB |

自作版は3割ほど速く、メモリも少ない。しかし GPU のある環境では、GPU の計算が失敗した
ときにしか使われない。GPU のない環境でも、大きなグラフの初期レイアウトは spring に
なる（0047）。NetworkX の更新のたびに写しを見直す手間に見合わない。

却下した代替案:

- **spring を igraph に置き換える**：C 実装で、3,000ノードを1秒以内に配置できた。
  速いが、依存と計算の経路が増える。
- **spring を自前で GPU 化する**：nx-cugraph に spring はない。自作になるので採らない。

## 帰結

- CPU の ForceAtlas2 は、ノード数の2乗に比例してメモリを使う。5,000ノードで約1.1 GB
  なので、同じ割合なら10,000ノードで約4.3 GB になる。GPU の計算が失敗して CPU に
  切り替わるときも同じだけ必要になる。
- spring は CPU の NetworkX で計算するので、数千ノードでは数十秒かかる。
- nx-cugraph は 26.12 が最終版である。将来の NetworkX で動かなくなったら、
  `GRAPH_BACKEND=cpu` で CPU の NetworkX に戻せる。
