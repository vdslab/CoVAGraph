import { useCallback, useEffect, useRef, useState } from 'react';
import { useChatStore } from '../stores/chatStore';

const GRAPHML_NAME = /\.(graphml|xml)$/i;

/**
 * Starting a chat's network from an uploaded GraphML file or a bundled sample.
 * Both open a turn that SSE completes; the sample stays marked as loading
 * until that turn ends.
 */
export const useNetworkImport = (chatId, isLoading) => {
  const fileInputRef = useRef(null);
  const [isUploading, setIsUploading] = useState(false);
  const [loadingSampleId, setLoadingSampleId] = useState(null);
  // Why a drop was refused before anything was sent, as a `t()` key.
  const [dropError, setDropError] = useState(null);

  useEffect(() => {
    if (!isLoading) setLoadingSampleId(null);
  }, [isLoading]);

  const uploadFile = async (file) => {
    setDropError(null);
    setIsUploading(true);
    try {
      await useChatStore.getState().uploadNetwork(chatId, file);
    } catch {
      // The store logged it and the api-error banner shows the reason.
    } finally {
      setIsUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleFileUpload = (event) => {
    const file = event.target.files[0];
    if (file) uploadFile(file);
  };

  // A drop bypasses the file dialog, so its limits (one file, `accept`) are
  // checked here.
  const handleFileDrop = (files) => {
    if (files.length !== 1) setDropError('Drop one file at a time.');
    else if (!GRAPHML_NAME.test(files[0].name)) setDropError('Only .graphml or .xml files can be uploaded.');
    else uploadFile(files[0]);
  };

  const handleSampleSelect = useCallback(async (sampleId) => {
    setDropError(null);
    setLoadingSampleId(sampleId);
    try {
      await useChatStore.getState().loadSampleNetwork(chatId, sampleId);
    } catch {
      setLoadingSampleId(null);
    }
  }, [chatId]);

  return {
    fileInputRef,
    isUploading,
    loadingSampleId,
    dropError,
    handleFileUpload,
    handleFileDrop,
    handleSampleSelect,
  };
};
