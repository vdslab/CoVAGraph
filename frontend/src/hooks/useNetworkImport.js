import { useCallback, useEffect, useRef, useState } from 'react';
import { useChatStore } from '../stores/chatStore';

/**
 * Starting a chat's network from an uploaded GraphML file or a bundled sample.
 * Both open a turn that SSE completes; the sample stays marked as loading
 * until that turn ends.
 */
export const useNetworkImport = (chatId, isLoading) => {
  const fileInputRef = useRef(null);
  const [isUploading, setIsUploading] = useState(false);
  const [loadingSampleId, setLoadingSampleId] = useState(null);

  useEffect(() => {
    if (!isLoading) setLoadingSampleId(null);
  }, [isLoading]);

  const handleFileUpload = async (event) => {
    const file = event.target.files[0];
    if (!file) return;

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

  const handleSampleSelect = useCallback(async (sampleId) => {
    setLoadingSampleId(sampleId);
    try {
      await useChatStore.getState().loadSampleNetwork(chatId, sampleId);
    } catch {
      setLoadingSampleId(null);
    }
  }, [chatId]);

  return { fileInputRef, isUploading, loadingSampleId, handleFileUpload, handleSampleSelect };
};
