import { fireEvent, render, screen } from '@testing-library/react';
import { createRef } from 'react';
import { describe, expect, it, vi } from 'vitest';
import NetworkDataChooser from '../components/NetworkDataChooser';


const samples = [
  {
    id: 'karate-club',
    name: "Zachary's Karate Club",
    description: 'A weighted friendship network.',
    node_count: 34,
    edge_count: 78,
    source_url: 'https://example.com/karate',
  },
];

const renderChooser = (overrides = {}) => {
  const props = {
    samples,
    catalogStatus: 'success',
    catalogError: null,
    busy: false,
    loadingSampleId: null,
    onUpload: vi.fn(),
    onSelectSample: vi.fn(),
    fileInputRef: createRef(),
    ...overrides,
  };
  render(<NetworkDataChooser {...props} />);
  return props;
};


const groupedSamples = [
  {
    id: 'syllabus-set-x',
    name: 'Set X: Information Science courses',
    description: 'An experiment network.',
    node_count: 23,
    edge_count: 195,
    source_url: 'https://example.com/syllabus',
    group: 'experiment',
  },
  { ...samples[0], group: 'more' },
  {
    id: 'syllabus-bachelor-major',
    name: 'Syllabi: Department courses',
    description: 'A whole network.',
    node_count: 2124,
    edge_count: 60953,
    source_url: 'https://example.com/syllabus',
    group: 'more',
  },
];


describe('NetworkDataChooser', () => {
  it('lists experiment networks first and folds the rest away', () => {
    const { container } = render(
      <NetworkDataChooser
        samples={groupedSamples}
        catalogStatus="success"
        catalogError={null}
        busy={false}
        loadingSampleId={null}
        onUpload={vi.fn()}
        onSelectSample={vi.fn()}
        fileInputRef={createRef()}
      />,
    );

    const details = container.querySelector('details.network-chooser__more');
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute('open');
    expect(details.querySelector('summary')).toHaveTextContent('More samples (2)');
    expect(details).toHaveTextContent("Zachary's Karate Club");
    expect(details).not.toHaveTextContent('Set X');
    expect(screen.getByText('Set X: Information Science courses')).toBeInTheDocument();
    expect(screen.getByText('60,953 edges')).toBeInTheDocument();
  });

  it('shows ungrouped samples without folding them', () => {
    const { container } = render(
      <NetworkDataChooser
        samples={samples}
        catalogStatus="success"
        catalogError={null}
        busy={false}
        loadingSampleId={null}
        onUpload={vi.fn()}
        onSelectSample={vi.fn()}
        fileInputRef={createRef()}
      />,
    );

    expect(container.querySelector('details')).toBeNull();
  });

  it('shows sample metadata and selects a sample', () => {
    const props = renderChooser();

    expect(screen.getByText('34 nodes')).toBeInTheDocument();
    expect(screen.getByText('78 edges')).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole('button', {
        name: "Load Zachary's Karate Club sample network",
      }),
    );

    expect(props.onSelectSample).toHaveBeenCalledWith('karate-club');
  });

  it('disables both input choices while a sample is loading', () => {
    const { fileInputRef } = renderChooser({ busy: true, loadingSampleId: 'karate-club' });

    expect(screen.getByRole('button', { name: 'Upload GraphML' })).toBeDisabled();
    // The hidden input too: a file handed to it directly must not upload.
    expect(fileInputRef.current).toBeDisabled();
    expect(screen.getByText("Loading Zachary's Karate Club…")).toBeInTheDocument();
    expect(
      screen.getByRole('button', {
        name: "Load Zachary's Karate Club sample network",
      }),
    ).toBeDisabled();
  });

  it('reports a catalog loading error without hiding file upload', () => {
    renderChooser({
      samples: [],
      catalogStatus: 'error',
      catalogError: 'Catalog unavailable',
    });

    expect(screen.getByRole('alert')).toHaveTextContent('Catalog unavailable');
    expect(screen.getByRole('button', { name: 'Upload GraphML' })).toBeEnabled();
  });
});
