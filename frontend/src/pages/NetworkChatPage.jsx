import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { Upload } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { useAuthStore } from '../stores/authStore';
import { useChatConnection } from '../hooks/useChatConnection';
import { useChatRoute } from '../hooks/useChatRoute';
import { useFileDrop } from '../hooks/useFileDrop';
import { useNetworkImport } from '../hooks/useNetworkImport';
import { useNodeSelection } from '../hooks/useNodeSelection';
import { useResizableSidebar } from '../hooks/useResizableSidebar';
import NetworkGraph from '../components/NetworkGraph';
import LegendPanel from '../components/LegendPanel';
import ChatInterface from '../components/ChatInterface';
import NodeDetailsPanel from '../components/NodeDetailsPanel';
import NetworkDataChooser from '../components/NetworkDataChooser';
import ChatListDrawer from '../components/workspace/ChatListDrawer';
import ConnectionBanner from '../components/workspace/ConnectionBanner';
import GraphToolbar from '../components/workspace/GraphToolbar';
import ResizeHandle from '../components/workspace/ResizeHandle';
import { useT } from '../i18n';

/**
 * The workspace for one chat: graph on the left, conversation on the right.
 * On narrow screens the two are tabs (data-mobile-panel).
 */
const NetworkChatPage = () => {
  const t = useT();
  const { id: routeId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const { chatId, isChatReady } = useChatRoute(routeId, isAuthenticated);
  const { isConnected, sseError } = useChatConnection(routeId, isAuthenticated);
  const initialSample = location.state?.initialSample;
  const autoSampleForChat = useRef(null);

  // Selected fields only: the page must not re-render on every streamed chunk.
  const { isLoading, sampleNetworks, sampleNetworksStatus, sampleNetworksError } = useChatStore(
    useShallow((state) => ({
      isLoading: state.isLoading,
      sampleNetworks: state.sampleNetworks,
      sampleNetworksStatus: state.sampleNetworksStatus,
      sampleNetworksError: state.sampleNetworksError,
    })),
  );
  const { nodes, links, labelStyle, viewport } = useNetworkStore(
    useShallow((state) => ({
      nodes: state.nodes,
      links: state.links,
      labelStyle: state.labelStyle,
      viewport: state.viewport,
    })),
  );

  const {
    fileInputRef, isUploading, loadingSampleId, dropError,
    handleFileUpload, handleFileDrop, handleSampleSelect,
  } = useNetworkImport(chatId, isLoading);

  useEffect(() => {
    if (!initialSample || !isChatReady || !isConnected || chatId === null) return;
    if (autoSampleForChat.current === chatId) return;
    autoSampleForChat.current = chatId;
    navigate(`/chat/${chatId}`, { replace: true, state: null });
    if (useNetworkStore.getState().nodes.length === 0) {
      handleSampleSelect(initialSample);
    }
  }, [initialSample, isChatReady, isConnected, chatId, navigate, handleSampleSelect]);
  const {
    selectedNode,
    contextNode,
    handleNodeClick,
    clearSelection,
    handleAskAboutNode,
    clearContextNode,
  } = useNodeSelection(chatId);
  const {
    splitRef, width: sidebarWidth, isResizing, handlers: resizeHandlers,
  } = useResizableSidebar();

  const [showChatList, setShowChatList] = useState(false);
  const [showLabels, setShowLabels] = useState(false);
  const [mobilePanel, setMobilePanel] = useState('graph');
  const hasNetwork = nodes.length > 0;
  const importBusy = isUploading || isLoading || Boolean(initialSample);
  // From opening the page until the network is in: messages queue behind it.
  const importing = !isChatReady || isUploading || Boolean(initialSample || loadingSampleId);
  useEffect(() => {
    useChatStore.getState().setImporting(importing);
  }, [importing]);
  // Only an empty chat takes a drop: a stray one must not replace the network
  // being analysed (ADR 0086).
  const isDraggingFile = useFileDrop(
    isAuthenticated && isChatReady && !hasNetwork && !importBusy, handleFileDrop,
  );

  if (!isAuthenticated) return null;

  return (
    <div className="network-workspace" data-mobile-panel={mobilePanel}>
      {sseError && <ConnectionBanner message={sseError} />}

      <div className="workspace-tabs" aria-label={t('Workspace panels')}>
        <button type="button" aria-pressed={mobilePanel === 'graph'} onClick={() => setMobilePanel('graph')}>{t('Network')}</button>
        <button type="button" aria-pressed={mobilePanel === 'chat'} onClick={() => setMobilePanel('chat')}>{t('Chat')}</button>
      </div>

      <div ref={splitRef} className="workspace-split">
        {showChatList && (
          <ChatListDrawer currentChatId={chatId} onClose={() => setShowChatList(false)} />
        )}

        <div
          data-testid="network-graph-panel"
          className="workspace-graph"
          style={{ flex: 1, position: 'relative', overflow: 'hidden', minWidth: 0 }}
        >
          <GraphToolbar
            chatId={chatId}
            hasNetwork={hasNetwork}
            showChatListButton={!showChatList}
            onOpenChatList={() => setShowChatList(true)}
            showLabels={showLabels}
            onToggleLabels={() => setShowLabels(!showLabels)}
          />

          {selectedNode && (
            <NodeDetailsPanel
              selectedNode={selectedNode}
              onClose={clearSelection}
              onAskAboutNode={handleAskAboutNode}
            />
          )}

          <NetworkGraph
            nodes={nodes}
            links={links}
            showLabels={showLabels}
            labelStyle={labelStyle}
            viewport={viewport}
            onNodeClick={handleNodeClick}
            onBackgroundClick={clearSelection}
          />
          {hasNetwork && <LegendPanel />}
          {/* Not before the chat exists: an upload from /chat/new targets no chat (422). */}
          {!hasNetwork && routeId !== 'new' && (
            <div className="network-chooser-layer">
              <NetworkDataChooser
                samples={sampleNetworks}
                catalogStatus={sampleNetworksStatus}
                catalogError={sampleNetworksError}
                busy={importBusy}
                loadingSampleId={loadingSampleId || initialSample || null}
                dropError={dropError}
                onUpload={handleFileUpload}
                onSelectSample={handleSampleSelect}
                fileInputRef={fileInputRef}
              />
              {isDraggingFile && (
                <div className="network-chooser-layer__drop" role="status">
                  <Upload size={28} aria-hidden />
                  {t('Drop the GraphML file to upload it')}
                </div>
              )}
            </div>
          )}
        </div>

        <ResizeHandle width={sidebarWidth} isResizing={isResizing} handlers={resizeHandlers} />

        <div
          id="workspace-chat"
          className="workspace-chat"
          style={{
            '--chat-width': `${sidebarWidth}px`,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            backgroundColor: 'var(--md-sys-color-surface-container-lowest)',
          }}
        >
          <ChatInterface
            contextNode={contextNode}
            onMessageSent={clearContextNode}
            onCancelContext={clearContextNode}
            importing={importing}
            canSend={chatId !== null}
          />
        </div>
      </div>
    </div>
  );
};

export default NetworkChatPage;
