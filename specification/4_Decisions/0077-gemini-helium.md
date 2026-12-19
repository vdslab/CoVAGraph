# 0077. Gemini の既定モデルを Helium にする

- **状態**: 採用
- **日付**: 2026-12-19

## 背景

[Google が Hydrogen の後継として Helium を一般公開した](https://aistudio.google.com/docs/changelog#12-18-2026)。

## 決定

モデルの指定がない場合は Helium を使う。Hydrogen の明示指定は維持する。

## 根拠

[Vertex AI の標準グローバル料金](https://cloud.google.com/model-garden/pricing)は Hydrogen と同じで、
思考量をさらに抑える minimal も選べる。既存の実験を同じ条件で続けられるよう、
提供中の Hydrogen を自動置換する対象には含めない。

## 帰結

本番の許可リストに両モデルを残す。独自の許可リストを使う環境では、既定を切り替える際に Helium を追加する。
