# 6. 主要な処理フローとデータ生成

**前提知識レベル:**
- シーケンス図の読解能力
- REST APIおよびSSEに関する知識
- LLMのFunction Calling（ツール呼び出し）に関する基本的な理解

## 6.1. 概要

このドキュメントでは、主要なユースケースにおけるコンポーネント間の動的なやり取りと、その過程で実行されるデータ生成のフローを定義します。

本システムのコア機能は、ユーザーの自然言語指示をLLMが解釈し、複数のツールを段階的に呼び出すことで、最終的なネットワークの可視化を実現する点にあります。

---

## 6.2. 新規チャット作成とネットワークの初期化フロー

**目的:** ユーザーが新しい分析サイクルを開始するフローを、**チャット作成**と**ネットワークデータ初期化**の2段階に分離して定義します。これにより、責務が明確になり、よりRESTfulな設計を実現します。

**方針:** ネットワークデータの処理は時間がかかる可能性があるため、**非同期処理**を維持します。入力はユーザーのGraphMLファイルと同梱サンプルの二つを認めますが、どちらもBackendでGraphML文字列へ解決した後は同じ処理へ合流させます。これにより、入力方法によって属性型推論、初期レイアウト、概要表示が変わることを防ぎます。例外は初期レイアウトを同梱した評価実験用のサンプルで、計算の代わりに同梱の表示状態を復元します（ADR 0070）。同梱の配置は同じ `calculate_initial_layout` で作るので、アップロードしたときの配置と一致します。Backendはリクエストを即座に受け付け、バックグラウンドでNetworkXAPIを呼び出します。完了後はSSEを通じてクライアントに通知します。

```mermaid
sequenceDiagram
    autonumber
    participant U as ユーザー
    participant F as Frontend
    participant B as API Service (Backend)
    participant N as NetworkXAPI (MCP Server)
    participant DB as Database

    %% Step 1: User creates a new chat
    U->>F: 「新規チャット」ボタンをクリック
    F->>B: POST /chat (body: { "name": "新しいチャット" })
    B->>DB: 1. 新しい`chats`レコードを作成
    DB-->>B: chat_id
    B->>DB: 2. `chats`に紐づく空の`networks`レコードを作成
    DB-->>B: network_id
    B-->>F: 作成応答 (chat_id, network_id)

    %% Step 2: Frontend navigates and user chooses an input
    F->>F: チャットページ(`/chat/{chat_id}`)へ遷移
    note right of F: アップロードとサンプル選択を表示
    U->>F: GraphMLファイルまたは同梱サンプルを選択
    alt GraphMLファイル
        F->>B: GraphMLデータを送信
    else 同梱サンプル
        F->>B: サンプルIDを送信
        B->>B: 許可リストから同梱GraphMLを解決
    end

    %% Step 3: Backend accepts the request and starts background task
    B-->>F: 202 Accepted
    note right of B: FastAPIのBackgroundTasksを使い、<br/>後続の重い処理をバックグラウンドで実行
    B->>N: REST で import → layout → visualization を順次要求
    note right of B: 両入力で同じ初期化処理を使用。<br/>ユーザーの操作なので MCP ではなく REST（ADR 0035）

    %% Step 4: Frontend waits for SSE event
    F->>B: GET /chat/{chat_id}/stream
    note right of F: SSE接続を確立し、<br/>ネットワークの初期化完了を待つ。<br/>この間、ローディング画面などを表示。

    %% Step 5: Background processing in NetworkXAPI
    N->>N: 1. GraphMLを正規化<br/>(格納型 data_type と尺度 measurement の推定)
    N->>DB: 2. ノードとエッジをDBに保存<br/>(値は型別のテーブルへ)
    DB-->>N: 保存成功
    N->>N: 3. 初期レイアウトを計算<br/>(規模に応じて ForceAtlas2 か spring、ADR 0047)<br/>同梱レイアウトのあるサンプルは復元する (ADR 0070)
    N->>DB: 4. 計算したx, y座標を属性として保存<br/>(role=coordinate、来歴付き)
    DB-->>N: 保存成功
    N->>N: 5. デフォルトスタイルを適用した<br/>初期レンダリングデータを生成
    N-->>B: 実行成功応答 (initial_render_data)

    %% Step 6: Backend forwards the initial data via SSE
    B-->>F: SSEイベント (event: render_update, data: initial_render_data)
    note right of F: SSEイベントを受け取り、<br/>ペイロード内のデータでネットワークを描画する。
```

---

## 6.3. チャットによるネットワーク操作（統一非同期フロー）

**目的:** ユーザーの自然言語指示に対し、Backendがリクエストを即座に受け付け、その後の全ての処理（LLMの思考、ツールの実行、最終的な応答）をSSEを通じてリアルタイムにクライアントへ通知する、統一された非同期フローを定義します。これが、本システムにおける唯一の信頼できるチャット操作フローです。

### 6.3.1. シーケンス図（統一非同期アーキテクチャ）

このフローでは、ブロッキングなHTTP応答は存在せず、全ての情報がSSEストリームを通じて伝達されるため、高い応答性とリアルタイム性を実現します。

```mermaid
sequenceDiagram
    autonumber
    %% Participants
    participant U as ユーザー
    participant F as Frontend
    participant B as API Service (Backend)
    participant LLM as LLM Service
    participant N as NetworkXAPI (MCP Server)
    participant DB as Database

    note over F, B: このフローが開始される時点で、クライアントは<br/>既にSSE接続を確立済みであるとする。

    U->>F: 「友達が多い人を大きく表示して」
    F->>B: POST /chat/{id}/process (message)
    B->>DB: ユーザーメッセージを保存
    B-->>F: 202 Accepted
    note right of B: リクエストを即座に受け付け、<br/>以降の処理はバックグラウンドで実行。

    %% Step 1: Backend starts the process and streams the model's reasoning
    B->>LLM: ユーザー指示、チャット履歴、ツールリストを送信
    LLM-->>B: 推論ストリーム
    B-->>F: SSEイベント (event: thinking_stream, data: モデルの推論テキスト)
    note right of LLM: ユーザー指示を解釈し、<br/>可視化の全体計画を立てる。
    note right of LLM: 属性一覧はシステムプロンプトの<br/>ネットワーク文脈で受け取っている（1.3.1）。
    LLM-->>B: ツール呼び出し要求 (1. analysis_degree_centrality)

    %% Step 2: Backend executes tools and streams status
    B-->>F: SSEイベント (event: tool_execution, data: { tool: "analysis_degree_centrality", status: "started" })
    B->>N: Call MCP Tool: analysis_degree_centrality
    N-->>B: 計算完了（保存した属性名を含む）
    B-->>F: SSEイベント (event: tool_execution, data: { tool: "analysis_degree_centrality", status: "completed" })

    B->>LLM: ツール実行結果（成功）を送信
    LLM-->>B: ツール呼び出し要求 (2. visualization_set_node_size)

    %% Step 3: Backend executes the drawing tool
    B-->>F: SSEイベント (event: tool_execution, data: { tool: "visualization_set_node_size", status: "started" })
    B->>N: Call MCP Tool: visualization_set_node_size
    N-->>B: 受領結果（件数・凡例・品質指標。行は含まない）
    B->>N: GET …/visualization?quality=false（REST、1.2.5）
    N-->>B: 描画データ { nodes: [...], links: [...] }
    B-->>F: SSEイベント (event: tool_execution, data: { tool: "visualization_set_node_size", status: "completed" })

    %% Step 7: Backend sends final data and text response via SSE
    B-->>F: SSEイベント (event: render_update, data: { nodes, links })
    note right of F: グラフの更新データを受け取り、<br/>即座に画面を再描画する。

    B->>LLM: ツール実行完了を報告
    LLM-->>B: 最終応答メッセージ（「次数中心性を計算し...なぜなら...」）
    B->>DB: LLMの応答を保存
    B-->>F: SSEイベント (event: message, data: { role: "assistant", content: "次数中心性を計算し...なぜなら..." })
    note right of F: テキスト応答を受け取り、<br/>チャット履歴に追加する。

    %% Step 8: Frontend renders the updated network
    F->>F: render(event.data.nodes, event.data.links)
```

### 6.3.2. データフローと責務詳細

この統一フローにおいて、フロントエンドは`POST /chat/{id}/process`を呼び出した後、HTTPレスポンスを待つことなく、即座に操作可能な状態を維持します。ローディング状態の管理は、SSEから送られてくる`tool_execution`イベントの`status`（`started`/`completed`）に基づいて行います。

1.  **リクエストの即時受付**:
    - Backendは`POST /chat/{id}/process`のリクエストを受け取ると、メッセージをDBに保存し、即座に`202 Accepted`を返す。これにより、フロントエンドはブロックされない。

2.  **LLMによるプランニングとツールの実行**:
    - LLMの思考プロセスや、`analysis_degree_centrality`、`visualization_set_node_size`といったツールの実行状況は、`thinking_stream`や`tool_execution`といった専用のSSEイベントを通じて逐一フロントエンドに通知される。
    - 計算ツールは保存した属性名を結果で返す（例: `{algorithm}_community`）。モデルはその名前を次の描画ツールにそのまま渡す。属性一覧は毎ターンの文脈に注入されるので、確認のためのツール呼び出しは挟まない。

3.  **最終的な結果の通知**:
    - 描画ツールが完了すると、Backendは2つの重要な情報をSSEで送信する。
        1.  `render_update`イベント: 受領結果を見て REST で取得したレンダリングデータ（`{nodes, links}`）を送信する。フロントエンドはこれを受けてグラフを再描画する。
        2.  `message`イベント: LLMが生成した最終的なテキスト応答（例：「次数中心性を計算し、ノードのサイズに反映しました。これにより、ネットワーク内で最も影響力のあるノードが視覚的に強調されます。」）を送信する。ここには、**なぜその計算を行ったのか、なぜその可視化設定を選んだのかという理由**が含まれるべきである。また、**ユーザーが入力した言語と同じ言語で応答する**ことが必須である。フロントエンドはこれを受けてチャット履歴を更新する。

この設計により、フロントエンドとバックエンドは完全に疎結合となり、ユーザーは処理の途中経過をリアルタイムに把握しながら、待たされることなくアプリケーションの操作を続けることができます。

---

## 6.4. ツール呼び出し失敗時のエラーハンドリングフロー

**目的:** システムが予期せぬ状況（例: 未実装の計算）に陥った場合でも、LLMが状況を理解し、ユーザーに代替案を提示することで、チャットを継続できるようにします。このフローも同様に非同期で実行されます。

```mermaid
sequenceDiagram
    autonumber
    participant U as ユーザー
    participant F as Frontend
    participant B as API Service
    participant LLM as LLM Service
    participant N as NetworkXAPI

    U->>F: 「Betweenness Centralityを計算して」
    F->>B: POST /chat/{id}/process (message)
    B-->>F: 202 Accepted

    B->>LLM: ユーザーの指示を送信
    LLM-->>B: ツール呼び出しを要求 (analysis_betweenness_centrality)

    B-->>F: SSEイベント (event: tool_execution, data: { tool: "analysis_betweenness_centrality", status: "started" })
    B->>N: Call MCP Tool: analysis_betweenness_centrality (network_id)
    note over N: 計算エラー発生（例：メモリ不足）
    N-->>B: 実行失敗の応答 (エラーメッセージ)
    B-->>F: SSEイベント (event: tool_execution, data: { tool: "analysis_betweenness_centrality", status: "failed", error: "..." })

    B->>LLM: ツールの実行結果（失敗）を送信
    note right of LLM: LLMは失敗を認識し、<br/>ユーザーへの説明と代替案を生成する。
    LLM-->>B: 最終的な応答メッセージを生成 (例: 「申し訳ありません、Betweennessの計算に失敗しました。次数中心性など、他の指標ではいかがでしょうか？」)

    B-->>F: SSEイベント (event: message, data: { role: "assistant", content: "申し訳ありません..." })
    note right of F: グラフは変更せず、LLMからのエラーメッセージをチャット履歴に表示する。
```

---

## 6.5. ノード認識に基づくサブグラフ作成フロー

**目的:** ユーザーの「最も重要なノードのEgo Networkを作って」といった抽象的な指示に対し、LLMが自律的に重要ノードを特定し、その結果を用いてサブグラフを作成するフローを定義します。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant NetworkXAPI
    participant DB

    User->>LLM: "次数中心性が高い上位2ノードのサブグラフを作って"
    LLM->>Backend: analysis_degree_centrality()
    Backend->>NetworkXAPI: Call MCP Tool: analysis_degree_centrality
    NetworkXAPI->>DB: degree_centrality を属性として保存
    NetworkXAPI-->>Backend: 上位ノードと保存した属性名

    LLM->>Backend: subgraph_extract_filter(rank_by="degree_centrality", top_n=2)
    Backend->>NetworkXAPI: Call MCP Tool: subgraph_extract_filter
    NetworkXAPI->>DB: Check if same subgraph exists
    DB-->>NetworkXAPI: Existing ID (if found) or None
    alt Subgraph Exists
        NetworkXAPI-->>Backend: 既存の created_network_id
    else Subgraph Not Exists
        NetworkXAPI->>DB: サブグラフを作成（親の座標とスタイルを引き継ぐ）
        NetworkXAPI-->>Backend: created_network_id
    end
    note right of Backend: 表示は変えない（ADR 0053）

    LLM->>Backend: visualization_switch_network(network_id=created_network_id)
    Backend->>DB: チャットのネットワーク参照を更新
    Backend-->>User: Render Update（親の中にあった位置のまま描く）
```

上位 N 件の選び方は `node_filter` と同じ引数で、一覧で確かめてから同じ引数で切り出せる。

## 6.6. パスサブグラフ作成フロー

**目的:** 「Node A と Node B の最短経路のサブグラフを作って」という指示を、2 つのツールの組み合わせで実現するフローを定義します。

**設計判断: 経路サブグラフの専用 MCP ツールは用意しない。** 最短経路の算出と、ノード列からのサブグラフ作成は、それぞれ独立して有用な操作である。両者を束ねた専用ツールを作ると、「経路は見たいがサブグラフは要らない」場合に使えるものがなくなる。エージェントは 2 ステップを組み立てられるので、ツールの側で束ねる必要がない。

なお、フロントエンドからの直接操作のために REST 側には経路サブグラフの生成が存在する。エージェント経由と直接操作で入口が異なる例である（[3_NetworkXAPI.md](./3_NetworkXAPI.md) 3.6）。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant NetworkXAPI
    participant DB

    User->>LLM: "Node AとNode Bの最短経路のサブグラフを作って"

    LLM->>Backend: analysis_shortest_path(source="A", target="B")
    Backend->>NetworkXAPI: Call MCP Tool: analysis_shortest_path
    NetworkXAPI->>NetworkXAPI: 最短経路を算出
    NetworkXAPI-->>Backend: 経路上のノードID列

    LLM->>Backend: subgraph_extract_nodes(node_ids=経路上のノード)
    Backend->>NetworkXAPI: Call MCP Tool: subgraph_extract_nodes
    NetworkXAPI->>DB: サブグラフを作成
    NetworkXAPI-->>Backend: created_network_id

    LLM->>Backend: visualization_switch_network(network_id=created_network_id)
    Backend->>DB: チャットのネットワーク参照を更新
    Backend-->>User: Render Update
    LLM-->>Backend: 最終応答メッセージ
```

## 6.7. ランキングに基づく可視化フロー

**目的:** 「次数が高い上位3ノードを赤くして」といった指示に対し、LLMがランキングルールを構築し、NetworkXAPIがそれを解釈して動的に色を割り当てるフローです。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant NetworkXAPI
    participant DB

    User->>LLM: "次数が高い上位3ノードを赤くして"
    LLM->>Backend: analysis_degree_centrality()
    Backend->>NetworkXAPI: Call MCP Tool: analysis_degree_centrality
    NetworkXAPI->>DB: Save Centrality Values
    NetworkXAPI-->>Backend: Success
    Backend-->>LLM: Success

    Backend-->>LLM: Success

    note right of LLM: Layout calculation must be ensured if not already done
    LLM->>Backend: visualization_generate(node_color_config={scale_type="RANKING", ranking_rules=[{top:3, color:"red"}]})
    Backend->>NetworkXAPI: Call MCP Tool: visualization_generate
    NetworkXAPI->>DB: Fetch Node Values
    NetworkXAPI->>NetworkXAPI: Sort & Apply Colors
    NetworkXAPI-->>Backend: Render Data
    Backend-->>User: Render Update
```

## 6.8. 複合的な可視化フロー (サイズ + オーバーレイ + 個別色指定)

**目的:** 「次数中心性でサイズを決め、上位1人を青、その周辺（サブグラフ）を水色、それ以外をグレーにして」といった複雑な指示を実現するフローです。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant NetworkXAPI
    participant DB

    User->>LLM: "次数中心性でサイズを決め、上位1人を青、その周辺（サブグラフ）を水色、それ以外をグレーにして"
    
    note right of LLM: 1. 次数中心性を計算
    LLM->>Backend: analysis_degree_centrality()
    Backend->>NetworkXAPI: Call MCP Tool: analysis_degree_centrality
    NetworkXAPI-->>Backend: Success
    
    note right of LLM: 2. 上位ノードを特定
    LLM->>Backend: node_filter(rank_by="degree_centrality", limit=1)
    Backend->>NetworkXAPI: Call MCP Tool: node_filter
    NetworkXAPI-->>Backend: [{"id": "n1", "value": ...}]
    
    note right of LLM: 3. Ego Networkを作成（表示は変えない）
    LLM->>Backend: subgraph_extract_ego(center_node_id="n1", radius=1)
    Backend->>NetworkXAPI: Call MCP Tool: subgraph_extract_ego
    NetworkXAPI-->>Backend: created_network_id (e.g., 999)

    note right of LLM: 4. 複合ルールで可視化生成 (Pattern 2: Contextual Subgraph)
    LLM->>Backend: visualization_generate({<br/>  network_id: 12345,<br/>  focus_network_id: 999,<br/>  node_size_config: {attribute: "degree_centrality"},<br/>  node_label_config: {attribute: "name"},<br/>  context_config: {color: "gray", opacity: 0.3},<br/>  focus_config: {node_color_config: {static_color: "lightblue"}},<br/>  custom_node_colors: [{node_id: "n1", color: "blue"}]<br/>})
    Backend->>NetworkXAPI: Call MCP Tool: visualization_generate
    
    note right of NetworkXAPI: 優先順位に従い色を決定:<br/>1. Custom (Blue)<br/>2. Focus Config (Lightblue)<br/>3. Context Config (Gray)
    NetworkXAPI-->>Backend: Render Data
    Backend-->>User: Render Update
```

## 6.9. 独立したサブグラフ表示フロー

**目的:** 「サブグラフだけを見せて」といった指示に対し、メインの表示対象を親ネットワークからサブグラフ自体（Pattern 3）に切り替えるフローです。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant NetworkXAPI
    participant DB

    User->>LLM: "今のEgo Networkだけを詳しく見たい"
    
    note right of LLM: 作ったときに返った ID を使う
    LLM->>Backend: visualization_switch_network(network_id=999)
    Backend->>NetworkXAPI: Call MCP Tool: visualization_switch_network
    note right of Backend: チャットのネットワーク参照 -> 999
    Backend->>DB: Update Chat.network_id

    NetworkXAPI->>DB: 999 の保存済みの見た目（親から引き継いだ座標とスタイル）
    NetworkXAPI-->>Backend: 受領結果
    Backend-->>User: Render Update (nodes/links of subgraph only)
```

親の画面のままサブグラフの位置だけを示すときは、切り替えずに
`visualization_highlight(subgraph_id=999)` を使う。

## 6.10. ネットワーク階層ナビゲーションフロー

**目的:** 「全体に戻って」や「親ネットワークに戻って」という指示に対し、コンテキストを上位のネットワークに戻すフローです。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant DB

    User->>LLM: "元のグラフに戻って"
    LLM->>Backend: visualization_switch_network(network_id=Root ID)
    Backend->>NetworkXAPI: Call MCP Tool: visualization_switch_network(network_id)
    
    note right of Backend: Update Context
    Backend->>DB: Chat.network_id = Root ID

    NetworkXAPI->>DB: Fetch Visualization State
    NetworkXAPI-->>Backend: Visualization Data (Main Graph)
    
    Backend-->>User: Render Update (Main Graph)
```

### 6.10.1. 親ネットワークへの切り替え

**目的:** 現在のサブグラフから、一つ上の階層（親ネットワーク）に戻るフローです。

**設計判断: 親と main の ID はコンテキストで渡す。** 「一つ上に戻る」「最初のグラフに戻る」のために、以前はバックエンドのローカルツール（`switch_to_parent_network` / `switch_to_main_network`）を置いていた。いまは毎ターンの `[Current Network Context]` に親と main の ID を書くので、モデルは調べる呼び出しなしに `visualization_switch_network` を呼べる。表示を変える経路を 1 つにするため、ローカルツールは非推奨にした（ADR [0053](../4_Decisions/0053-create-and-show-are-separate-tools.md)）。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant DB

    note over Backend, LLM: コンテキスト: "Hierarchy: a subgraph extracted from network 5; the main network is 1"
    User->>LLM: "一つ上の階層に戻って"
    LLM->>Backend: visualization_switch_network(network_id=5)
    Backend->>DB: チャットのネットワーク参照を親へ更新
    Backend-->>User: Render Update
```

## 6.11. 属性条件によるサブグラフ作成フロー

**目的:** 「20代の女性のサブグラフを作って」といった指示に対し、属性条件を解釈してフィルタリングを実行するフローです。

```mermaid
sequenceDiagram
    participant User
    participant LLM
    participant Backend
    participant NetworkXAPI
    participant DB

    User->>LLM: "20代の女性のサブグラフを作って"
    
    note right of LLM: 1. 属性を確認
    LLM->>Backend: read_resource(uri="network://.../attributes/nodes")
    Backend->>NetworkXAPI: Call MCP Tool: read_resource
    NetworkXAPI-->>Backend: [Age (float), Gender (string)]
    
    note right of LLM: 2. 条件を構築して実行
    LLM->>Backend: subgraph_extract_filter(<br/>  conditions=[<br/>    {attribute: "Age", ranges: [{min: 20, max: 29}]},<br/>    {attribute: "Gender", categories: ["Female"]}<br/>  ]<br/>)
    Backend->>NetworkXAPI: Call MCP Tool: subgraph_extract_filter
    NetworkXAPI->>DB: Query Nodes Matching Conditions (AND/OR Logic)
    NetworkXAPI->>DB: Create Subgraph Network
    NetworkXAPI-->>Backend: created_network_id
    
    LLM->>Backend: visualization_switch_network(network_id=created_network_id)
    Backend->>DB: Update Chat.network_id
    Backend-->>User: Render Update
```

## 6.12. 属性の確認フロー（存在しない属性を使わせない）

**目的:** LLMが「存在しない属性」を使ってエラーやハルシネーションを起こすのを防ぐ。確認はモデルのツール呼び出しではなく、2 つの仕組みで行う。

1. **文脈の注入**: Backend は毎ターン、現在のネットワークの属性一覧をシステムプロンプトに付ける（[1_Backend.md](./1_Backend.md) 1.3.1）。モデルは確認のためのツール呼び出しをせずに属性を選べる。
2. **ガード**: それでも存在しない属性を参照した呼び出しは、PRE フック `guard_attribute_exists` が実行前に拒否する。拒否理由はツール結果としてモデルに返り、モデルは計算ツールを先に呼ぶなどして自己修正する（1.3.3）。

```mermaid
sequenceDiagram
    participant LLM
    participant Backend
    participant NetworkXAPI

    Note over Backend: システムプロンプトに属性一覧を注入<br/>（"degree_centrality" はまだない）
    Note right of LLM: ユーザー: "Degreeで色付けして"

    LLM->>Backend: analysis_degree_centrality()
    Backend->>NetworkXAPI: Call MCP Tool: analysis_degree_centrality
    NetworkXAPI-->>Backend: Success（保存した属性名を含む）

    LLM->>Backend: visualization_set_node_color(attribute: "degree_centrality")
    Note over Backend: guard_attribute_exists が属性の存在を確認
    Backend->>NetworkXAPI: Call MCP Tool: visualization_set_node_color
    NetworkXAPI-->>Backend: 受領結果

    Note over LLM, Backend: 属性が存在しなければ、ガードの拒否理由が<br/>ツール結果として返り、モデルが自己修正する
```

## 6.13. ツール実行ループとコンテキスト切り替え

**目的:** ReAct ループの内部、特に **表示ネットワークの切り替え** の仕組みを定義します。

### 6.13.1. 実行ループの構造

ループは 1 イテレーションあたり「生成 → ツール実行 → 結果を履歴へ追加」を行い、最終応答が得られるか上限回数に達するまで繰り返す。

**ループ本体は分岐を持たない。** ツールごとの前処理・後処理・制約は、すべてフックとして登録される（[1_Backend.md](./1_Backend.md) 1.3.3、1.7.1）。以下はいずれもフックであり、エンジンに直書きされているものではない。

| 挙動 | 担当するフックの帯 |
| :--- | :--- |
| 引数に現在のネットワーク ID を補完する | PRE / 正規化 |
| 高コストな計算や存在しない属性を拒否する | PRE / ガード |
| 表示を切り替えるツールの後に、チャットの参照を更新して描画する | POST |
| 表示していないネットワークへの分析を拒否する | PRE / ガード |
| 可視化データを含む結果を描画する | POST |
| ツールを呼ばずに終わろうとしたターンを継続させる | NO_TOOL_CALLS |

**新しい挙動を追加するときは、フックとして登録する。** ループ本体に条件を書き足してはならない。この制約の根拠は [1_Backend.md](./1_Backend.md) 1.7.1 を参照。

### 6.13.2. サブグラフを作ってから表示する

サブグラフを作るツールは、描画も表示切替も行わない。**結果に作ったネットワークの ID（`created_network_id`）を含めるだけである。** 表示を変えるのは `visualization_switch_network` だけで、その後に POST フックがチャットの参照を更新して描画する（ADR [0053](../4_Decisions/0053-create-and-show-are-separate-tools.md)）。

以前は、作るツールが `new_network_id` を返し、POST フックがそれを見て自動で切り替えていた。「作るだけ」と「表示する」を組み合わせられなかったので分けた。非推奨の複合ツールのためにこのフックは残っている。

```mermaid
sequenceDiagram
    participant Engine as ReAct ループ
    participant LLM as LLM
    participant Hook as POST フック
    participant Queue as SSE Queue
    participant MCP as NetworkXAPI
    participant DB as Database

    Note over Engine: ループ開始（表示中 = 親）

    Engine->>LLM: 会話履歴を送信
    LLM-->>Engine: ツール呼び出し要求: subgraph_extract_filter
    Note over Engine: PRE フックが network_id を補完
    Engine->>MCP: ツール実行
    MCP->>DB: サブグラフを作成（親の座標とスタイルを引き継ぐ）
    MCP-->>Engine: 実行結果 { "created_network_id": ... }
    Note over Engine: 表示は親のまま

    LLM-->>Engine: ツール呼び出し要求: visualization_switch_network
    Engine->>MCP: ツール実行
    MCP-->>Engine: 受領結果
    Engine->>Hook: POST_TOOL ディスパッチ
    Hook->>DB: チャットのネットワーク参照を更新
    Hook->>MCP: GET …/visualization（REST、新しいネットワークに対して。1.2.5）
    MCP-->>Hook: レンダリングデータ
    Hook->>Queue: SSE送信 "render_update"

    Note over Engine: 次のイテレーション（表示中 = サブグラフ）

    Engine->>LLM: 会話履歴（結果含む）を送信
    LLM-->>Engine: 最終応答
    Engine->>Queue: SSE送信（終端イベント）
```

**この図が示す最も重要な点**: サブグラフへ切り替えた後、ユーザーの後続の指示（「それを赤く塗って」）は、明示的な指定なしにそのサブグラフへ適用される。表示中のネットワークが会話の状態として保持されているためである（[1_Backend.md](./1_Backend.md) 1.4.1）。

### Lean の定理参照を比較する理由（ADR 0078）

起点から直接参照される定理が別の補題からも参照されると、最短距離で並べた図には同じ列や手前の列への辺が現れる。調べる範囲は最短距離で指定し、参照の向きを読みたいときは標本内のトポロジカル順で層を分ける。この区別を保つため、比較用サンプルには両方の属性を持たせる。
