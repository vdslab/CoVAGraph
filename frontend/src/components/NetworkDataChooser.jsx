import { ExternalLink, Network, Upload } from "lucide-react";
import "./NetworkDataChooser.css";
import { useT } from '../i18n';

const SampleGrid = ({ samples, busy, loadingSampleId, onSelectSample }) => {
  const t = useT();
  return (
  <div className="network-chooser__samples">
    {samples.map((sample) => {
      const isLoading = loadingSampleId === sample.id;
      return (
        <article className="network-chooser__sample" key={sample.id}>
          <button
            type="button"
            className="network-chooser__sample-button"
            onClick={() => onSelectSample(sample.id)}
            disabled={busy}
            aria-label={t('Load {name} sample network', { name: sample.name })}
          >
            <span className="network-chooser__sample-name">
              {isLoading ? t('Loading {name}…', { name: sample.name }) : sample.name}
            </span>
            <span className="network-chooser__sample-description">
              {t(sample.description)}
            </span>
            <span className="network-chooser__sample-stats">
              <span>{t('{count} nodes', { count: sample.node_count.toLocaleString('en-US') })}</span>
              <span>{t('{count} edges', { count: sample.edge_count.toLocaleString('en-US') })}</span>
            </span>
          </button>
          <a
            className="network-chooser__source"
            href={sample.source_url}
            target="_blank"
            rel="noreferrer"
            aria-label={t('Open the source for {name}', { name: sample.name })}
          >
            {t('Dataset source')} <ExternalLink size={12} aria-hidden />
          </a>
        </article>
      );
    })}
  </div>
  );
};

// The evaluation's networks come first; everything else is folded away (ADR 0070).
const NetworkDataChooser = ({
  samples,
  catalogStatus,
  catalogError,
  busy,
  loadingSampleId,
  dropError,
  onUpload,
  onSelectSample,
  fileInputRef,
}) => {
  const t = useT();
  const experimentSamples = samples.filter(
    (sample) => sample.group === "experiment",
  );
  const moreSamples = samples.filter((sample) => sample.group !== "experiment");
  const gridProps = { busy, loadingSampleId, onSelectSample };

  return (
    <section
      className="network-chooser"
      aria-labelledby="network-chooser-title"
    >
      <div className="network-chooser__intro">
        <div className="network-chooser__icon" aria-hidden>
          <Network size={24} />
        </div>
        <div>
          <h2 id="network-chooser-title">{t('Choose a network to explore')}</h2>
          <p>
            {t('Upload your own GraphML data, or start with a sample network.')}
          </p>
        </div>
      </div>

      <input
        ref={fileInputRef}
        className="network-chooser__file-input"
        type="file"
        accept=".graphml,.xml"
        onChange={onUpload}
        disabled={busy}
        tabIndex={-1}
      />
      <button
        type="button"
        className="btn btn-primary network-chooser__upload"
        onClick={() => fileInputRef.current?.click()}
        disabled={busy}
      >
        <Upload size={17} aria-hidden />
        {busy && !loadingSampleId ? t('Importing GraphML…') : t('Upload GraphML')}
      </button>
      <p className="network-chooser__drop-hint">
        {t('You can also drag and drop a file here.')}
      </p>
      {dropError && (
        <p className="network-chooser__status network-chooser__status--error" role="alert">
          {t(dropError)}
        </p>
      )}

      <div className="network-chooser__divider" aria-hidden>
        <span>{t('or try a sample')}</span>
      </div>

      {catalogStatus === "loading" && (
        <p className="network-chooser__status" role="status">
          {t('Loading sample networks…')}
        </p>
      )}

      {catalogStatus === "error" && (
        <p
          className="network-chooser__status network-chooser__status--error"
          role="alert"
        >
          {catalogError || t('Sample networks could not be loaded.')}
        </p>
      )}

      {experimentSamples.length > 0 && (
        <SampleGrid samples={experimentSamples} {...gridProps} />
      )}

      {moreSamples.length > 0 && experimentSamples.length > 0 && (
        <details className="network-chooser__more">
          <summary>{t('More samples ({count})', { count: moreSamples.length })}</summary>
          <SampleGrid samples={moreSamples} {...gridProps} />
        </details>
      )}

      {moreSamples.length > 0 && experimentSamples.length === 0 && (
        <SampleGrid samples={moreSamples} {...gridProps} />
      )}
    </section>
  );
};

export default NetworkDataChooser;
