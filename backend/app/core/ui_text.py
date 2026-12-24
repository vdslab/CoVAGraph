"""The app's own sentences in the chat, in Japanese or English (ADR 0085).

Only what the backend writes itself: upload steps, the data overview, and the
replies used when the model produced none. The English sentence is the key; one
without a translation is shown in English.
"""

JAPANESE = {
    # Progress of a turn
    "Analyzing your request": "依頼を確認しています",
    # Upload steps (upload_service.py)
    "Upload": "アップロード",
    "Importing GraphML data": "GraphML を読み込んでいます",
    "Loading saved layout": "保存済みの配置を読み込んでいます",
    "Calculating initial layout": "最初の配置を計算しています",
    "Generating initial visualization": "ネットワークを描画しています",
    "Inspecting uploaded data": "データの内容を確認しています",
    "Graph uploaded and initialized successfully.": "ネットワークを読み込みました。",
    'The upload failed during "{step}": {error}': (
        "読み込みに失敗しました（{step}）: {error}"
    ),
    # Data overview (llm/context.py)
    "Uploaded network": "読み込んだネットワーク",
    "{nodes} nodes, {edges} edges": "{nodes} ノード、{edges} エッジ",
    "- **Name:** {value}": "- **名前:** {value}",
    "- **Description:** {value}": "- **説明:** {value}",
    "- **Size:** {value}": "- **規模:** {value}",
    " (average degree {value})": "（平均次数 {value}）",
    "- **Large network:** the first layout was shortened to finish quickly, and "
    'the drawing is dense. Ask to narrow it down (e.g. "reduce the network") to '
    "see measured options.": (
        "- **大きなネットワーク:** 早く表示するため、最初の配置は計算を途中で"
        "打ち切りました。線や点が密集して見えます。「ネットワークを絞り込みたい」の"
        "ように頼むと、絞り込み方の候補と、それぞれで残る規模を確認できます。"
    ),
    "directed": "有向",
    "undirected": "無向",
    "- **Density:** {value} ({kind})": "- **密度:** {value}（{kind}）",
    "- **Type:** {kind}": "- **種類:** {kind}",
    "- **Edge weights:** {min}–{max}": "- **エッジの重み:** {min}–{max}",
    ", {count} distinct values": "、{count} 種類の値",
    " — used by force-directed layouts by default": (
        "。力学モデルの配置では自動で使われます"
    ),
    "Node attributes": "ノードの属性",
    "Edge attributes": "エッジの属性",
    "- **{label}:** could not be read": "- **{label}:** 読み取れませんでした",
    "- **{label}:** none": "- **{label}:** なし",
    "- **{label} ({count}):**": "- **{label}（{count} 個）:**",
    "  - also: {names}": "  - ほかに: {names}",
    "... and {count} more": "ほか {count} 個",
    " [min: {min}, max: {max}]": " [最小: {min}、最大: {max}]",
    " [values: {values}]": " [値: {values}]",
    "- **Already applied:** {layout} layout, uniform node size and colour": (
        "- **現在の表示:** {layout} で配置し、ノードの大きさと色はそろえています"
    ),
    # Replies used when the model gave none
    "Something went wrong while finishing this reply. Please try again.": (
        "返答を仕上げる途中で問題が起きました。もう一度お試しください。"
    ),
    "I have processed your request.": (
        "処理は終わりましたが、エージェントから説明が返ってきませんでした。"
    ),
    "I have completed the requested actions, but the process reached its step "
    "limit before generating a final report.": (
        "操作は行いましたが、1回の返答で使える手順の上限に達したため、"
        "結果をまとめられませんでした。"
    ),
    "I could not verify the number of edges between groups.": (
        "グループ間のエッジを集計できなかったため、本数は未確認です。"
    ),
}


def say(language: str, english: str, **values: object) -> str:
    """`english` in the given language, with `{name}` placeholders filled in."""
    text = JAPANESE.get(english, english) if language == "ja" else english
    return text.format(**values) if values else text
