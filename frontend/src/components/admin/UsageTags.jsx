import { useState } from 'react';
import { deleteUsageTag, getApiErrorMessage, saveUsageTag } from '../../services/api';
import { useT } from '../../i18n';
import { toLocalInput, when } from '../../utils/adminFormat';
import { formatTokenCount, formatTotalCost } from '../../utils/usageFormat';

const blank = () => ({ id: null, name: '', startsAt: toLocalInput(new Date()) });
const tokens = (totals) =>
  `${formatTokenCount(totals.input_tokens)} / ${formatTokenCount(totals.output_tokens)}`;

/**
 * Named moments with what was spent from each: until the next one, and to date
 * (ADR 0093). `onChanged` makes the list editable.
 */
const UsageTags = ({ tags, onShow, onChanged }) => {
  const t = useT();
  const [draft, setDraft] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const run = async (request) => {
    setBusy(true);
    setError('');
    try {
      await request();
      setDraft(blank());
      onChanged();
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event) => {
    event.preventDefault();
    run(() => saveUsageTag({
      id: draft.id ?? undefined,
      name: draft.name.trim(),
      starts_at: new Date(draft.startsAt).toISOString(),
    }));
  };

  const remove = (tag) => {
    if (!window.confirm(t('Delete the tag “{name}”? The usage itself stays.', { name: tag.name }))) return;
    run(() => deleteUsageTag(tag.id));
  };

  return (
    <section className="admin-card" aria-label={t('Tags')}>
      <h3>{t('Tags')}</h3>
      <p className="admin-muted admin-usage__hint">
        {t('A tag marks a moment, such as the start of a study. Its section runs until the next tag.')}
      </p>
      {onChanged && (
        <form className="admin-usage__controls" onSubmit={submit}>
          <label>
            <span>{t('Tag name')}</span>
            <input type="text" value={draft.name} maxLength={100} required
              onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
          </label>
          <label>
            <span>{t('Starts at')}</span>
            <input type="datetime-local" value={draft.startsAt} required
              onChange={(event) => setDraft({ ...draft, startsAt: event.target.value })} />
          </label>
          <button type="submit" className="btn btn-primary" disabled={busy || !draft.name.trim()}>
            {draft.id ? t('Save tag') : t('Add tag')}
          </button>
          {draft.id && (
            <button type="button" className="btn btn-outline" onClick={() => setDraft(blank())}>
              {t('Cancel')}
            </button>
          )}
        </form>
      )}
      {error && <p role="alert" className="admin-user-form__error">{error}</p>}
      {tags.length === 0 ? <p className="admin-muted">{t('No tags yet.')}</p> : (
        <div className="admin-usage__scroll">
          <table className="admin-table">
            <thead>
              <tr>
                <th scope="col">{t('Tag')}</th>
                <th scope="col">{t('From')}</th>
                <th scope="col">{t('To')}</th>
                <th scope="col" className="num">{t('Tokens in / out')}</th>
                <th scope="col" className="num">{t('Cost in this section')}</th>
                <th scope="col" className="num">{t('Cost since this tag')}</th>
                <th scope="col">{t('Actions')}</th>
              </tr>
            </thead>
            <tbody>
              {[...tags].reverse().map((tag) => (
                <tr key={tag.id}>
                  <td>{tag.name}</td>
                  <td>{when(tag.starts_at)}</td>
                  <td>{tag.ends_at ? when(tag.ends_at) : t('Now')}</td>
                  <td className="num">{tokens(tag.section)}</td>
                  <td className="num"><strong>{formatTotalCost(tag.section)}</strong></td>
                  <td className="num">{formatTotalCost(tag.to_date)}</td>
                  <td className="admin-usage__actions">
                    <button type="button" onClick={() => onShow(tag)}
                      aria-label={t('Show the section of {name}', { name: tag.name })}>{t('Show')}</button>
                    {onChanged && (
                      <>
                        <button type="button" disabled={busy}
                          aria-label={t('Edit {name}', { name: tag.name })}
                          onClick={() => setDraft({
                            id: tag.id, name: tag.name, startsAt: toLocalInput(new Date(tag.starts_at)),
                          })}>{t('Edit')}</button>
                        <button type="button" disabled={busy} onClick={() => remove(tag)}
                          aria-label={t('Delete {name}', { name: tag.name })}>{t('Delete')}</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};

export default UsageTags;
