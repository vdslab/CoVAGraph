import { serverDefaultLabel } from '../../utils/llmModels';
import { useT } from '../../i18n';

const SERVER_DEFAULT = 'server-default';
const encode = (provider, model) => (provider && model ? `${provider}::${model}` : SERVER_DEFAULT);

/** Picks an account's default model. `onChange` gets both as null for the server's. */
const DefaultModelSelect = ({ providers, provider, model, onChange, ...props }) => {
  const t = useT();
  const value = encode(provider, model);
  const offered = value === SERVER_DEFAULT || providers.some((p) =>
    p.models.some((m) => encode(p.id, m.id) === value));

  const pick = (event) => {
    const [nextProvider, nextModel] = event.target.value === SERVER_DEFAULT
      ? [null, null] : event.target.value.split('::');
    onChange(nextProvider, nextModel);
  };

  return (
    <select {...props} value={value} onChange={pick}>
      <option value={SERVER_DEFAULT}>{serverDefaultLabel(providers)}</option>
      {!offered && <option value={value}>{t('{model} (unavailable)', { model })}</option>}
      {providers.map((p) => (
        <optgroup key={p.id} label={p.label}>
          {p.models.map((m) => <option key={m.id} value={encode(p.id, m.id)}>{m.label}</option>)}
        </optgroup>
      ))}
    </select>
  );
};

export default DefaultModelSelect;
