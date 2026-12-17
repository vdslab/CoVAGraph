import { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { registerTools } from './modelContext';
import { createTools } from './tools';

/**
 * Register the page's WebMCP tools for as long as the app is mounted
 * (ADR 0076). Renders nothing. Mounted only when the build asked for the tools.
 */
const WebMcpTools = () => {
  const navigate = useNavigate();
  // Tools are registered once; they navigate with the latest function.
  const navigateRef = useRef(navigate);
  useEffect(() => {
    navigateRef.current = navigate;
  }, [navigate]);

  useEffect(() => {
    const controller = new AbortController();
    const tools = createTools({ navigate: (to) => navigateRef.current(to) });
    registerTools(tools, controller.signal).then((names) => {
      if (names.length) console.info(`WebMCP: ${names.length} tools registered`);
    });
    return () => controller.abort();
  }, []);

  return null;
};

export default WebMcpTools;
