import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { diagnoseModel, getModelPolicy, saveModelPolicy } from '../services/api';
import { useChatStore } from '../stores/chatStore';
import './AdminPage.css';

const key = (provider, model) => JSON.stringify([provider, model]);

export default function ModelAdminPage() {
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
    setBusy('Saving…');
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
    if (test && !window.confirm(`Send a short test prompt to ${model}? Provider charges may apply.`)) return;
    const id = test ? key(provider, model) : provider;
    setBusy(test ? `Testing ${model}…` : 'Fetching provider catalog…');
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
        <h2>LLM models</h2>
        <Link to="/admin">All chats</Link>
      </div>
      <div className="admin-card admin-page__head">
        <div>
          <strong>{policy ? `${allowed.length} enabled · ${policy.source === 'database' ? 'Admin settings' : 'Environment settings'}` : 'Model settings'}</strong>
          <p>The server default applies when neither the chat nor the user has selected a model.</p>
          <span role="status">{busy || message || (policy && !valid ? 'Choose an enabled default to save.' : '')}</span>
        </div>
        <button className="btn btn-primary" disabled={!!busy || !valid} onClick={save}>Save changes</button>
      </div>
      {policy?.providers.map((p) => (
        <section className="admin-card" key={p.id}>
          <div className="admin-page__head">
            <h3>{p.label}</h3>
            <button className="btn btn-outline" disabled={!!busy}
              onClick={() => diagnose('discover', p.id, p.models[0].id)}>List provider models</button>
          </div>
          {Array.isArray(results[p.id]) ? (
            <details open>
              <summary>{results[p.id].length} listed · Only supported models below can be enabled. Access may vary.</summary>
              <pre>{results[p.id].join('\n')}</pre>
            </details>
          ) : results[p.id]}
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead><tr><th>Model</th><th>Allow</th><th>Default</th><th>Connection</th></tr></thead>
              <tbody>
                {p.models.map((m) => {
                  const id = key(p.id, m.id);
                  const enabled = allowed.includes(id);
                  return (
                    <tr key={id}>
                      <td>{m.label}</td>
                      <td><input type="checkbox" aria-label={`Allow ${m.label}`} checked={enabled} disabled={!!busy}
                        onChange={() => {
                          setAllowed(enabled ? allowed.filter((x) => x !== id) : [...allowed, id]);
                          if (selected === id) setSelected('');
                          setMessage('Unsaved changes');
                        }} /></td>
                      <td><input type="radio" name="default" aria-label={`Default ${m.label}`}
                        checked={selected === id} disabled={!enabled || !!busy}
                        onChange={() => { setSelected(id); setMessage('Unsaved changes'); }} /></td>
                      <td><button className="btn btn-outline" disabled={!!busy}
                        onClick={() => diagnose('test', p.id, m.id)}>Test</button> {results[id]}</td>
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
