import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { diagnoseModel, getModelPolicy, saveModelPolicy } from '../services/api';
import { useChatStore } from '../stores/chatStore';
import { useT } from '../i18n';
import './AdminPage.css';

const key = (provider, model) => JSON.stringify([provider, model]);

export default function ModelAdminPage() {
  const t = useT();
  const [policy, setPolicy] = useState(null);
  const [allowed, setAllowed] = useState([]);
  const [selected, setSelected] = useState('');
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [results, setResults] = useState({});

  useEffect(() => {
    getModelPolicy().then(({ data }) => {
      const enabled = [];
      for (const p of data.providers) {
        for (const m of p.models) {
          if (m.enabled) enabled.push(key(p.id, m.id));
          if (m.default && m.enabled) setSelected(key(p.id, m.id));
        }
      }
      setAllowed(enabled);
      setPolicy(data);
    }).catch(() => setMessage('Could not load model settings.'));
  }, []);

  async function save() {
    setBusy(t('Saving…'));
    try {
      await saveModelPolicy({ allowed: allowed.map((id) => JSON.parse(id)), default: JSON.parse(selected) });
      setPolicy({ ...policy, source: 'database' });
      setMessage('Saved for all users.');
      useChatStore.getState().fetchLlmProviders().catch(() => {});
    } catch {
      setMessage('Could not save. Reload to check the current settings.');
    } finally {
      setBusy('');
    }
  }

  async function diagnose(action, provider, model) {
    const test = action === 'test';
    if (test && !window.confirm(t('Send a short test prompt to {model}? Provider charges may apply.', { model }))) return;
    const id = test ? key(provider, model) : provider;
    setBusy(test ? t('Testing {model}…', { model }) : t('Fetching provider catalog…'));
    try {
      const { data } = await diagnoseModel(action, provider, model);
      setResults((old) => ({ ...old, [id]: test ? 'Connected' : data }));
    } catch {
      setResults((old) => ({ ...old, [id]: 'Request failed' }));
    } finally {
      setBusy('');
    }
  }

  const valid = allowed.includes(selected);
  return (
    <div className="admin-page model-admin">
      <div className="admin-page__head">
        <h2>{t('LLM models')}</h2>
        <Link to="/admin" className="admin-back">{t('← All chats')}</Link>
      </div>
      <div className="admin-card admin-page__head">
        <div>
          <strong>{policy ? `${t('{count} enabled', { count: allowed.length })} · ${policy.source === 'database' ? t('Admin settings') : t('Environment settings')}` : t('Model settings')}</strong>
          <p>{t('The server default applies when neither the chat nor the user has selected a model.')}</p>
          <span role="status">{busy || t(message) || (policy && !valid ? t('Choose an enabled default to save.') : '')}</span>
        </div>
        <button className="btn btn-primary" disabled={!!busy || !valid} onClick={save}>{t('Save changes')}</button>
      </div>
      {policy?.providers.map((p) => (
        <section className="admin-card" key={p.id}>
          <div className="admin-page__head">
            <h3>{p.label}</h3>
            <button className="btn btn-outline" disabled={!!busy}
              onClick={() => diagnose('discover', p.id, p.models[0].id)}>{t('List provider models')}</button>
          </div>
          {Array.isArray(results[p.id]) ? (
            <details open>
              <summary>{t('{count} listed · Only supported models below can be enabled. Access may vary.', { count: results[p.id].length })}</summary>
              <pre>{results[p.id].join('\n')}</pre>
            </details>
          ) : results[p.id] && t(results[p.id])}
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead><tr><th>{t('Model')}</th><th>{t('Allow')}</th><th>{t('Default')}</th><th>{t('Connection')}</th></tr></thead>
              <tbody>
                {p.models.map((m) => {
                  const id = key(p.id, m.id);
                  const enabled = allowed.includes(id);
                  return (
                    <tr key={id}>
                      <td>{m.label}</td>
                      <td><input type="checkbox" aria-label={t('Allow {name}', { name: m.label })} checked={enabled} disabled={!!busy}
                        onChange={() => {
                          setAllowed(enabled ? allowed.filter((x) => x !== id) : [...allowed, id]);
                          if (selected === id) setSelected('');
                          setMessage('Unsaved changes');
                        }} /></td>
                      <td><input type="radio" name="default" aria-label={t('Default {name}', { name: m.label })}
                        checked={selected === id} disabled={!enabled || !!busy}
                        onChange={() => { setSelected(id); setMessage('Unsaved changes'); }} /></td>
                      <td><button className="btn btn-outline" disabled={!!busy}
                        onClick={() => diagnose('test', p.id, m.id)}>{t('Test')}</button> {results[id] && t(results[id])}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}
