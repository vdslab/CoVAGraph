# 0. アーキテクチャ設計

**前提知識レベル:**

- C4モデルに関する基本的な理解
- Webアプリケーションの一般的な構成（フロントエンド、バックエンド、DB）に関する知識

## 0.1. C4モデル

本ドキュメントでは、システムの構造を段階的に理解しやすくするために「C4モデル」という考え方を採用し、概観（コンテキスト）から詳細（コンテナー）へと掘り下げて説明します。

### 0.1.1. コンテキスト図 (Context Diagram)

システム全体の概観を示します。ユーザーがどのようにシステムとやり取りし、どの外部システムと連携するかを表します。

```mermaid
graph TD
    user["ユーザー<br/>研究者、開発者"]

    subgraph "CoVAGraph System"
        webApplication["Web Application<br/>ネットワークの可視化と<br/>対話分析プラットフォーム"]
    end

    llmServices["LLM Services<br/>交換可能なプロバイダ<br/>(クラウド / ローカル)"]

    user -- "自然言語による操作・分析指示<br/>(HTTPS)" --> webApplication
    webApplication -- "可視化されたネットワーク<br/>チャット応答" --> user
    webApplication -- "指示解釈、ツールプランニング依頼<br/>(API/HTTPS)" --> llmServices

    style user fill:#d1e0ff,stroke:#333,stroke-width:2px
    style llmServices fill:#ffccd1,stroke:#333,stroke-width:2px
```

| 要素                | 説明                                                                                             |
| :------------------ | :----------------------------------------------------------------------------------------------- |
| **ユーザー**        | ネットワークの可視化や分析を行う研究者や開発者。                                                 |
| **Web Application** | 本システムのコア機能を提供するWebアプリケーション。                                              |
| **LLM Services**    | 指示解釈、ツールプランニング、応答生成に用いる大規模言語モデル。特定ベンダに固定せず、プロバイダ抽象を介して差し替え可能とする（0.6 参照）。 |

### 0.1.2. コンテナー図 (Container Diagram)

アプリケーションを構成する主要なコンテナー（サービス）と、それらの間のデータの流れ、および利用技術を示します。

```mermaid
graph TD
    user[ユーザー] -- "HTTPS" --> webBrowser["Web Browser<br/>SPAクライアント"]

    subgraph "Docker Environment"
        frontendService["Frontend Service<br/>UIを提供"]
        apiService["API Service<br/>ビジネスロジック担当"]
        networkXAPI["NetworkXAPI<br/>MCP Server (Network Calculation)"]
        database[("Database<br/>データ永続化")]
    end

    llmService["LLM Services<br/>外部API"]

    webBrowser -- "Loads SPA (HTTPS)" --> frontendService
    webBrowser -- "API Calls (HTTPS)" --> apiService

    apiService -- "MCP Tool Calls (Streamable HTTP)" --> networkXAPI
    apiService -- "描画データ・GraphML の import/export (REST)" --> networkXAPI
    apiService -- "データ永続化 (SQL)" --> database
    networkXAPI -- "計算結果の属性を保存 (SQL)" --> database
    apiService -- "LLM呼び出し (HTTPS)" --> llmService

    style webBrowser fill:#d1e0ff,stroke:#333,stroke-width:2px
    style frontendService fill:#82b3ff,stroke:#333,stroke-width:2px
    style apiService fill:#94e2d5,stroke:#333,stroke-width:2px
    style networkXAPI fill:#f5c2e7,stroke:#333,stroke-width:2px
    style database fill:#f9e2af,stroke:#333,stroke-width:2px
```

### 0.1.3. エージェントコンセプトモデル (Agent Concept Model)

ユーザー（UI）、LLM、Agent、およびツール間の相互作用の概念モデルを示します。
AgentはLLMを頭脳として利用し、ツールを通じて外部世界（DB等）と作用しながらユーザーの要求に応えます。

```mermaid
flowchart TD
    %% クラス定義（スタイル調整）
    classDef ui fill:#fff,stroke:#333,stroke-width:2px;
    classDef agent fill:#f4f4f4,stroke:#333,stroke-width:2px,rx:10,ry:10;
    classDef llm fill:#fff,stroke:#333,stroke-width:1px;
    classDef tool fill:#fff,stroke:#333,stroke-width:1px,shape:rect;

    %% 1. 上部（UI画面）
    UI("Application / UI"):::ui

    %% 2. LLM（楕円）
    LLM([LLM]):::llm

    %% 3. Agentシステム（大きな枠）
    subgraph AgentScope
        direction TB
        
        %% Agent本体
        Agent(Agent):::agent
        
        %% Tool（四角）
        Tool[tool]:::tool
    end

    %% 4. データベース（円柱）
    DB[(Database)]:::tool

    %% --- 矢印と接続 ---
    
    %% UI -> Agent
    UI --> |Message| Agent

    %% Agent <-> LLM
    Agent -- "Prompt <br/> Function define" --> LLM
    LLM -- "Function Name <br/>& argument" --> Agent

    %% Agent <-> Tool
    Agent -- "Call" --> Tool
    Tool -- "Response" --> Agent

    %% Tool <-> DB
    Tool <--"save/load"--> DB

    %% Agent全体 -> UI (左側の大きな矢印)
    Agent -->|Message/Visualization| UI

```

UI の外観は下図の通り。左に会話、右に可視化キャンバスを置き、会話が唯一の操作手段であることを示す。

![Agent UI コンセプト](../images/agent_ui_concept.png)

## 0.2. データ永続化

本システムにおけるデータの永続化は、目的の異なる2つの仕組みによって実現されています。

- **サーバーサイド (Database)**:
  - **目的**: アプリケーションのコアとなるデータを安全に保管し、ユーザーセッションを跨いで状態を維持する。
  - **技術**: PostgreSQL
  - **永続化されるデータ**:
    - ユーザーアカウント情報（ハッシュ化されたパスワードを含む）
    - 各ユーザーの会話履歴
    - メッセージ（ユーザーの発言、LLMの応答）とツール実行の記録
    - ネットワークの構造（ノード・エッジ）と属性データ。元データ由来のものと、計算によって追加されたレイアウト座標や中心性指標の双方を含む
  - **設計判断**: アップロードされた GraphML は原文のまま保存せず、インポート時にノード・エッジ・属性へ分解して格納する。分析対象は個々の属性値であり、原文を保持しても再パースが必要になるだけで利点がないため。したがって「元の GraphML ファイル」を復元する経路は存在せず、エクスポートは常に現在の DB 状態からの再生成となる。
  - **補足**: テーブルと列の全体像は [`common/schema.md`](../../common/schema.md)（モデルから生成した ER 図）に、設計の意図は[データベーススキーマ仕様](./4_Database.md)にあります。

- **クライアントサイド (Web Browser)**:
  - **目的**: ユーザーの利便性向上。再ログインの手間を省き、シームレスな認証状態を維持する。
  - **技術**: `HttpOnly`属性を付与したCookie
  - **永続化されるデータ**:
    - 認証用のJSON Web Token (JWT)
  - **役割**: API Serviceが発行したJWTをブラウザがCookieとして安全に保存する。以降のAPIリクエストでは、ブラウザが自動的にCookieをリクエストヘッダーに含めて送信するため、クライアントサイドのJavaScriptがトークンにアクセスする必要はない。
  - **セキュリティ**: `HttpOnly`属性により、JavaScriptからのCookieへのアクセスが禁止されるため、XSS（クロスサイトスクリプティング）攻撃によるトークン窃取のリスクを大幅に軽減します。これは、`localStorage`を利用する方法よりも安全です。

## 0.3. リアルタイム通信方針

サーバーからクライアントへの非同期な情報通知には、**HTTP Streaming (Server-Sent Events)** を利用する。

- **採用理由**:
  - **シンプルさ**: WebSocketのような双方向通信プロトコルは、今回の要件に対して過剰である。共同編集機能のようなクライアントからのリアルタイムな操作はスコープ外であり、サーバーからの一方向の通知で十分である。
  - **軽量さと実装の容易さ**: SSEは標準的なHTTP上で動作するため、既存のインフラストラクチャとの親和性が高く、実装が容易である。クライアント側もブラウザ標準の`EventSource` APIで簡単に扱うことができる。
  - **要件への適合**: LLMの思考プロセスのストリーミングや、計算完了通知といった現在の要件は、サーバーからクライアントへのプッシュ通知で完結する。SSEはこれらの要件を効率的に満たす。

- **主な用途**:
  - ネットワーク操作（計算・可視化適用）の完了通知と、更新されたレンダリングデータの送信。
  - 大規模ネットワークにおけるレイアウト計算などの進捗通知。
  - LLMの思考プロセスやツール実行状況のストリーミング。

この決定は、「実装を不必要に複雑にしない」という全体方針に合致する。

## 0.4. 非機能要件

### 0.4.1. パフォーマンス

- **LLM連携処理 (`/chat/process`)**:
  - **目標**: ユーザーのメッセージ受信からLLMの最終応答（ストリーミング終了）までの中央値を5秒とする。
  - **補足**: この時間は外部LLMサービスの応答時間に大きく依存するため、あくまで目標値とする。

### 0.4.2. 可用性

- **目標稼働率**: 99.5%
- **メンテナンス**: 定期メンテナンスは事前に通知の上、週末の深夜帯に実施する。

### 0.4.3. 拡張性

- **永続的な状態はデータベースに置く**: 会話、ネットワーク、計算結果、スタイルはすべて外部のデータベースに永続化し、サービスインスタンスには残さない。
- **API サービスは 1 プロセスで動かす**: 次の状態はプロセス内にしかないため、API サービスは水平スケールアウトしない。
  - SSE の配信（購読者キューと再接続用のバッファ、`llm/events.py`）
  - パラメータ調整の排他（`asyncio.Lock`）
  - MCP ツール定義のキャッシュ

  ワーカーを増やすと、ターンを処理するプロセスとブラウザが購読するプロセスが食い違う。複数プロセスにするには、配信と排他をプロセス外（データベースやメッセージブローカー）へ移す必要がある（行ロックとの関係は [1_Backend.md](./1_Backend.md) 1.2.6）。
- **非同期処理**: LLM の応答とツール実行（重いレイアウト計算を含む）は、リクエストを受理した後にバックグラウンドのターンとして処理し、途中経過と結果を**Server-Sent Events (SSE)**でクライアントに通知する（1_Backend.md 1.2.2）。

### 0.4.4. セキュリティ

- **認証**: [認証仕様](./5_Authentication.md)で定義されたJWTとHttpOnly Cookieによるセキュアな認証方式を実装する。
- **データ保護**: パスワードはハッシュ化して保存し、平文では保持しない。
- **脆弱性対策**: 主要なWeb脆弱性（XSS, CSRF, SQLインジェクション）に対する基本的な対策をフレームワークの機能を用いて実施する。

### 0.4.5. 接続安定性

- **再試行ロジック**: ネットワークの一時的な切断やタイムアウトに対して、フロントエンド側で指数バックオフを用いた自動再試行（リトライ）を行う。
- **タイムアウト設定**: LLM処理などの長時間タスクを考慮し、適切なタイムアウト値を設定する（例: 60秒）。
- **自動復旧**: データベース接続やコンテナの障害時に自動的に再起動・再接続を行う構成とする（Docker restart policy, DB pool pre-ping）。

## 0.5. Agent Policy (Core Principles)

本システムのエージェントは、以下の原則に従って設計・実装される。

### 0.5.1. Chat-Based Visual Analytics
- 従来のWIMPインターフェースをチャット駆動の操作に置き換える。
- エージェントはユーザーの意図をツール呼び出しに変換する実行エンジンとして振る舞う。

### 0.5.2. Minimalism & Precision
- **原則**: ユーザーが明示的に要求したこと「のみ」を実行する。
- **装飾の禁止**: 明示的な指示がない限り、色やサイズなどの視覚属性を自動的に割り当てない（デフォルトはUniform）。
- **例**: "Analyze largest component" という指示に対しては、サブグラフ作成とレイアウト計算のみを行い、勝手な色付けは行わない。

### 0.5.3. User Agency (ユーザー主体性)
- **提案ベース**: 可視化マッピング（色、サイズ）を変更する場合は、適用する前にユーザーに提案を行う。ただし、ユーザーが「見やすくして」のように曖昧に依頼した場合は、エージェントの判断で最適なマッピングを適用して事後報告すること許容される。
- **状態の保存**: 部分的な更新（例：レイアウトのみ変更）を行う際、既存の視覚設定（色など）は可能な限り維持する。 `visualization_get_state` を用いて現在ユーザーが見ている状態を把握してから変更を加える。

### 0.5.4. Action First & Verification
- **即時実行**: 計画を語るだけでなく、可能な限りそのターンでツールを実行する。
- **検証**: 属性に基づいて操作を行う際は、`network_list_node_attributes` 等を用いてデータの存在確認を行うことが推奨される。

> Agent Policy の実装は `backend/app/services/llm/prompts.py`（常時ポリシー）と `backend/app/services/llm/hooks/builtin/`（強制）に分かれる。プロンプトの指示は無視されうるが、フックによる拒否は無視できない。この使い分けの根拠は [1_Backend.md](./1_Backend.md) を参照。

## 0.6. LLM プロバイダの抽象化

### 0.6.1. 決定

エージェントループは特定の LLM ベンダの SDK に直接依存しない。`backend/app/services/llm/providers/` に置かれた抽象基底クラス `LLMProvider` を介してのみモデルと会話し、具体的なアダプタ（クラウド商用モデル群およびローカル実行モデル）はその実装として差し替える。

利用するプロバイダとモデルは環境変数で既定を与えつつ、**チャットごとに永続化される**。会話の途中でモデルを切り替えても、その会話は最後に選ばれたモデルで再開する。

### 0.6.2. 根拠

- **研究上の要請**: 本システムの評価対象はエージェントの振る舞いであり、単一モデルに固定すると「観測した挙動がモデル固有か設計由来か」を切り分けられない。同一のツール群・同一のプロンプトに対して複数モデルを差し替えられることが、評価の前提条件になる。
- **再現性とコスト**: ローカル実行モデルを同じ経路で扱えることで、外部 API の課金と可用性に依存せずに実験を反復できる。
- **契約の一本化**: アダプタは、ストリーム片・ツール呼び出し・思考の 3 つを共通の型に正規化して返す。この正規化があるため、エンジン側にベンダ分岐が入らない。

### 0.6.3. 帰結

- 新しいプロバイダの追加は、抽象基底クラスの実装を 1 つ増やすことに閉じる。エンジン・フック・スキルは変更しない。
- **思考の扱いだけはプロバイダごとに異なる。** ネイティブの推論ストリームを持つモデル（現在の Gemini・Claude の全モデルと、Vertex AI のオープンモデル）と、持たないためにプロンプトで `<thought>` タグを書かせるモデル（OpenAI・LM Studio）がある。同じプロバイダ内のモデル世代の違い（推論量の指定方法など）はアダプタが吸収し、エンジンには見せない（ADR [0043](../4_Decisions/0043-model-generations-and-pricing.md)）。両方を同時に要求すると出力が二重化するため、エンジンはプロバイダの申告に応じてシステムプロンプトの変種を切り替える。この分岐はプロバイダ抽象が吸収しきれない唯一の差であり、意図的に露出させている（`LLMProvider.supports_native_thinking`）。
- モデルとプロバイダが会話に紐づく以上、会話の再生には当時のモデル情報が必要になる。データモデルはこれを保持する（[4_Database.md](./4_Database.md)）。

## CoVAGraph の単一サーバー運用（ADR 0068）

チャットの進行と SSE の配信先はバックエンドのメモリにある。更新中にリクエストが別プロセスに渡ると応答を引き継げないため、本番は単一プロセスで運用し、利用者と停止時間を調整して更新する。配信の入口は Cloudflare Tunnel とし、Web サーバーが同じオリジンで静的ファイルと API を扱う。SSE の途中経過をまとめて送らないように中継時のバッファリングを切る。

推論費用を運用者が負担するため、アカウント発行をサーバー上の操作に限る。保存済みのチャットにもモデル制限が及ぶよう、一覧を絞り込んだ上でプロバイダー生成時にも許可を確認する。
