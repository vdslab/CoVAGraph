import { useStrings } from '../i18n';
import './PrivacyPage.css';

/**
 * How the app handles data (ADR 0090). Every sentence states what the app does
 * now: change it together with the models offered, what is stored, or backups.
 */
const CONTENT = {
  ja: {
    title: 'プライバシー',
    intro: 'CoVAGraph は、修士論文の研究のために開発・運用しているネットワーク分析ツールです。このページでは、利用中に扱うデータについて説明します。',
    sections: [
      {
        heading: '保存するデータ',
        items: [
          'ユーザー名、言語とモデルの設定、パスワード（元に戻せない形に変換して保存します）',
          'アップロードしたネットワークと、その分析結果',
          'チャットの内容、描画した図、質問や調整パネルへの回答',
          '分析の記録（使ったモデル、実行した処理、トークン数、日時、エラーなど）',
        ],
        note: 'これらは運用者が管理するサーバーに保存します。故障に備えて、データベースのバックアップも定期的に取ります。',
      },
      {
        heading: '使う目的',
        items: [
          '分析と描画を行い、結果を表示するため',
          'ツールの動作を確認し、改善するため',
          '修士論文の研究で、使われ方を分析するため',
        ],
        note: '評価実験に参加する方のデータは、実験の説明書と同意書に従って扱います。',
      },
      {
        heading: '外部に送るデータ',
        items: [
          'チャットに答えるため、メッセージ、それまでの会話、ネットワークの情報（ノード名、属性、分析結果など）を、選んだ AI モデルを提供する Google Cloud に送ります。',
          '一部の Claude モデル（Opus 5.6、Fable 5.2）では、送った内容が開発元の Anthropic にも共有され、30 日間保持されます。',
          '通信は Cloudflare を経由します。',
          '文字の表示に Google Fonts を使うため、IP アドレスなどの接続情報が Google に伝わります。',
        ],
      },
      {
        heading: '見られる人',
        items: [
          'ほかの利用者は、あなたのチャットやネットワークを見たり操作したりできません。',
          '運用者は、研究と保守のために、すべてのチャットと分析の記録を見ることができます。',
        ],
      },
      {
        heading: 'ブラウザーに保存するもの',
        items: [
          'ログイン状態を保つための Cookie と、ユーザー名などの表示用の情報を保存します。広告やアクセス解析のための Cookie は使いません。',
        ],
      },
      {
        heading: 'お願い',
        items: [
          '個人情報や機密情報を含むデータは、アップロードしたり入力したりしないでください。',
        ],
      },
      {
        heading: '削除とお問い合わせ',
        items: [
          'データの削除を希望する場合や質問がある場合は、アカウントを発行した運用者に連絡してください。バックアップに含まれるデータは、そのバックアップを消すときに削除されます。',
        ],
      },
    ],
    updated: '最終更新：2026年12月24日',
  },
  en: {
    title: 'Privacy',
    intro: "CoVAGraph is a network analysis tool built and run for a master's thesis. This page explains how it handles your data.",
    sections: [
      {
        heading: 'What is stored',
        items: [
          'Your username, language and model settings, and your password (stored in a form that cannot be reversed)',
          'The networks you upload and the results of analyzing them',
          'Your chats, the drawings made, and your answers to questions and tuning panels',
          'A record of each analysis: the model used, the steps run, token counts, times and errors',
        ],
        note: 'This is stored on a server managed by the operator. The database is backed up regularly in case of failure.',
      },
      {
        heading: 'What it is used for',
        items: [
          'Running analyses, drawing networks and showing you the results',
          'Checking that the tool works and improving it',
          "Studying how the tool is used, for the master's thesis",
        ],
        note: 'If you take part in an evaluation study, your data is handled as described in its information sheet and consent form.',
      },
      {
        heading: 'What is sent elsewhere',
        items: [
          'To answer a chat, your message, the conversation so far and information about the network (such as node names, attributes and results) are sent to Google Cloud, which provides the AI model you chose.',
          'With some Claude models (Opus 5.6 and Fable 5.2), what is sent is also shared with their developer, Anthropic, and kept for 30 days.',
          'Traffic passes through Cloudflare.',
          'Text is displayed with Google Fonts, so connection details such as your IP address reach Google.',
        ],
      },
      {
        heading: 'Who can see it',
        items: [
          'Other users cannot see or change your chats or networks.',
          'The operator can see every chat and analysis record, for research and maintenance.',
        ],
      },
      {
        heading: 'What is kept in your browser',
        items: [
          'A cookie that keeps you signed in, and display information such as your username. No advertising or analytics cookies are used.',
        ],
      },
      {
        heading: 'Please note',
        items: ['Do not upload or enter data that contains personal or confidential information.'],
      },
      {
        heading: 'Deletion and questions',
        items: [
          'To have your data deleted, or to ask a question, contact the operator who gave you your account. Data in a backup is deleted when that backup is.',
        ],
      },
    ],
    updated: 'Last updated: December 24, 2026',
  },
};

const PrivacyPage = () => {
  const content = useStrings(CONTENT);
  return (
    <article className="container privacy">
      <h1>{content.title}</h1>
      <p>{content.intro}</p>
      {content.sections.map(({ heading, items, note }) => (
        <section key={heading}>
          <h2>{heading}</h2>
          {items.length === 1 ? <p>{items[0]}</p> : (
            <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul>
          )}
          {note && <p>{note}</p>}
        </section>
      ))}
      <p className="privacy__updated">{content.updated}</p>
    </article>
  );
};

export default PrivacyPage;
