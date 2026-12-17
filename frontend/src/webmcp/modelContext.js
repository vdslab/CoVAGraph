// The only module that touches the WebMCP API (ADR 0076). WebMCP is in a
// Chrome origin trial and its names may still change; when they do, change
// this file only. Checked on Chrome 159 run with --enable-features=WebMCP:
// `document.modelContext.registerTool(tool, { signal })`, unregistered by
// aborting the signal.

/** The browser's tool registry, or null where WebMCP is not available. */
export const modelContext = (doc = globalThis.document) => {
  const context = doc?.modelContext;
  return context && typeof context.registerTool === 'function' ? context : null;
};

/** Whether this build asked for the tools: `VITE_WEBMCP=true`, development only. */
export const webMcpRequested = (env = import.meta.env) => env.VITE_WEBMCP === 'true';

const text = (value) => ({
  content: [{ type: 'text', text: typeof value === 'string' ? value : JSON.stringify(value, null, 2) }],
});

/**
 * Wrap a tool whose `run(input)` returns plain data or throws. A thrown error
 * becomes a result that says what went wrong, so the agent can correct itself
 * instead of seeing a bare rejection.
 */
const toWebMcp = ({ run, ...tool }) => ({
  ...tool,
  execute: async (input) => {
    try {
      return text(await run(input ?? {}));
    } catch (error) {
      return { ...text(`Error: ${error?.message ?? error}`), isError: true };
    }
  },
});

/**
 * Register `tools` until `signal` aborts. Returns the names registered; none
 * where WebMCP is missing. A tool the browser refuses is logged and skipped,
 * so one bad definition does not hide the others.
 */
export const registerTools = async (tools, signal, context = modelContext()) => {
  if (!context) return [];
  const registered = [];
  for (const tool of tools) {
    // Unmounted while registering (StrictMode remounts at once): not an error.
    if (signal.aborted) break;
    try {
      await context.registerTool(toWebMcp(tool), { signal });
      registered.push(tool.name);
    } catch (error) {
      if (signal.aborted) break;
      console.warn(`WebMCP: could not register ${tool.name}:`, error);
    }
  }
  return registered;
};
