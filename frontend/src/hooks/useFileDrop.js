import { useEffect, useRef, useState } from 'react';

const carriesFiles = (event) => Array.from(event.dataTransfer?.types ?? []).includes('Files');

/**
 * Files dropped anywhere on the page. `onFiles` gets them while `enabled`;
 * otherwise the drop is refused. Either way the browser must not open the
 * file, which would leave the page.
 */
export const useFileDrop = (enabled, onFiles) => {
  const [isDragging, setIsDragging] = useState(false);
  const onFilesRef = useRef(onFiles);
  useEffect(() => {
    onFilesRef.current = onFiles;
  }, [onFiles]);

  useEffect(() => {
    const handleDragOver = (event) => {
      if (!carriesFiles(event)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = enabled ? 'copy' : 'none';
      setIsDragging(enabled);
    };
    const handleDragLeave = (event) => {
      // Moving between elements also fires this; only leaving the window has
      // no element to go to.
      if (event.relatedTarget === null) setIsDragging(false);
    };
    const handleDrop = (event) => {
      if (!carriesFiles(event)) return;
      event.preventDefault();
      setIsDragging(false);
      if (enabled) onFilesRef.current(Array.from(event.dataTransfer.files));
    };
    window.addEventListener('dragenter', handleDragOver);
    window.addEventListener('dragover', handleDragOver);
    window.addEventListener('dragleave', handleDragLeave);
    window.addEventListener('drop', handleDrop);
    return () => {
      window.removeEventListener('dragenter', handleDragOver);
      window.removeEventListener('dragover', handleDragOver);
      window.removeEventListener('dragleave', handleDragLeave);
      window.removeEventListener('drop', handleDrop);
    };
  }, [enabled]);

  return enabled && isDragging;
};
