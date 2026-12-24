import axios from 'axios';
import { translateMessage } from '../i18n';

const api = axios.create({
  baseURL: '/api', // Proxy handles the rest
  headers: {
    'Content-Type': 'application/json',
  },
  withCredentials: true, // Important for HttpOnly cookies
  timeout: 60000, // 60 seconds timeout
});

// Network errors, timeouts and 5xx are retried with exponential backoff.
const RETRY_COUNT = 3;
const RETRY_DELAY_MS = 1000;

const isRetryable = (error) => error.code === 'ECONNABORTED'
  || error.message === 'Network Error'
  || error.response?.status >= 500;

const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

const rawErrorMessage = (error) => {
  const detail = error.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => item?.msg).filter(Boolean);
    if (messages.length > 0) return messages.join(', ');
  }
  if (detail && typeof detail.message === 'string') return detail.message;
  return error.message || 'Unknown error occurred';
};

/** Why a request failed, in the language of the screens. */
export const getApiErrorMessage = (error) => translateMessage(rawErrorMessage(error));

// A `responseType: 'blob'` request gets its JSON error body as a Blob too,
// which would hide FastAPI's `detail` from getApiErrorMessage.
export const readBlobErrorBody = async (data) => {
  if (!(data instanceof Blob)) return data;
  try {
    return JSON.parse(await data.text());
  } catch {
    return data;
  }
};

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const config = error.config;

    if (config && isRetryable(error)) {
      config.retryCount = config.retryCount ?? 0;
      if (config.retryCount < RETRY_COUNT) {
        config.retryCount += 1;
        await wait(RETRY_DELAY_MS * 2 ** (config.retryCount - 1));
        return api(config);
      }
    }

    if (error.response?.status === 401) {
      // Auth endpoints handle their own 401s (wrong credentials, checkAuth for
      // logged-out visitors). Redirecting here would reload the page and wipe
      // the error message the form is about to show.
      if (config?.url?.includes('/auth/')) return Promise.reject(error);
      // A hard navigation: the auth store cannot be imported here (it imports
      // this module), and the reload clears every other store too.
      window.location.href = '/login';
    }

    // Tell the UI (App's ErrorBanner) what went wrong.
    if (error.response) {
      error.response.data = await readBlobErrorBody(error.response.data);
    }
    window.dispatchEvent(new CustomEvent('api-error', {
      detail: {
        message: getApiErrorMessage(error),
        status: error.response?.status,
        url: config?.url,
      },
    }));

    return Promise.reject(error);
  }
);

// --- Auth ------------------------------------------------------------------

// OAuth2PasswordRequestForm takes form data, not JSON.
export const login = (username, password) =>
  api.post('/auth/token', new URLSearchParams({ username, password }), {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  });

export const register = (username, password, language) =>
  api.post('/auth/register', { username, password, language });

export const logout = () => api.post('/auth/logout');

export const getCurrentUser = () => api.get('/auth/users/me');

// The signed-in user, or null for a visitor (never a 401).
export const getSession = () => api.get('/auth/session');

// --- Chats -----------------------------------------------------------------

// Get all chats
export const getChats = () => api.get('/chat');

// Get specific chat
export const getChat = (chatId) => api.get(`/chat/${chatId}`);

// Get chat messages
export const getChatMessages = (chatId) => api.get(`/chat/${chatId}/messages`);

// Export network
export const exportNetwork = (chatId) =>
  api.get(`/chat/${chatId}/export`, { responseType: 'blob' });

// Get node details
export const getNodeDetails = (networkId, nodeId) => 
  api.get(`/networks/${networkId}/nodes/${nodeId}`);

// Create chat
// `presentation_mode` ('ui' | 'text', ADR 0069) is fixed once the chat exists.
export const createChat = (name, provider, model, presentationMode) =>
  api.post('/chat', {
    name, provider, model,
    ...(presentationMode ? { presentation_mode: presentationMode } : {}),
  });

// Update chat (e.g. rename, or pin its LLM provider/model)
export const updateChat = (chatId, data) => api.patch(`/chat/${chatId}`, data);

// List available LLM providers/models a chat can be pinned to
export const getLlmProviders = () => api.get('/chat/providers');

// One-paragraph summary of each tool, shown on hover over a tool call (ADR 0060)
export const getToolDescriptions = () => api.get('/chat/tools');

// List and load the bundled sample networks
export const getSampleNetworks = () => api.get('/chat/samples');

export const loadSampleNetwork = (chatId, sampleId) =>
  api.post(`/chat/${chatId}/samples/${sampleId}`);

// Persisted interactions: an ask_user question and a parameter tuning panel
export const getInputRequest = (chatId, requestId) =>
  api.get(`/chat/${chatId}/inputs/${requestId}`);

// Thumbnail positions of one layout on the chat's network; nothing is saved (ADR 0055)
export const getLayoutPreview = (chatId, layout) =>
  api.get(`/chat/${chatId}/layout-preview`, { params: { layout } });

export const listViewVersions = (chatId) => api.get(`/chat/${chatId}/view-versions`);

export const getViewVersionThumbnail = (chatId, number) =>
  api.get(`/chat/${chatId}/view-versions/${number}/thumbnail`);

// A picture of the canvas for a version, sent once (ADR 0064)
export const putViewVersionImage = (chatId, number, blob) =>
  api.put(`/chat/${chatId}/view-versions/${number}/image`, blob, {
    headers: { 'Content-Type': blob.type },
  });

export const viewVersionImageUrl = (chatId, number) =>
  `/api/chat/${chatId}/view-versions/${number}/image`;

export const restoreViewVersion = (chatId, number) =>
  api.post(`/chat/${chatId}/view-versions/${number}/restore`);

export const getParameterTuning = (chatId, tuningId) =>
  api.get(`/chat/${chatId}/tunings/${tuningId}`);

// `sentVia` labels an apply made through WebMCP (ADR 0076).
export const applyParameterTuning = (chatId, tuningId, values, sentVia = null) =>
  api.post(`/chat/${chatId}/tunings/${tuningId}/apply`, {
    values,
    ...(sentVia ? { sent_via: sentVia } : {}),
  });

// Token usage and estimated cost of every LLM task in a chat
export const getChatUsage = (chatId) => api.get(`/chat/${chatId}/usage`);

// Detailed usage as a JSON file, per call and with the tools run (ADR 0065)
export const exportChatUsage = (chatId) =>
  api.get(`/chat/${chatId}/usage/export`, { responseType: 'blob' });
export const exportUserUsage = () => api.get('/users/me/usage/export', { responseType: 'blob' });

// Every chat, read only, for the users ADMIN_USERNAMES names (ADR 0075).
export const getAdminChats = (userId) => api.get('/admin/chats', { params: { user_id: userId } });
export const getAdminChat = (chatId) => api.get(`/admin/chats/${chatId}`);
export const exportAdminChat = (chatId) =>
  api.get(`/admin/chats/${chatId}/export`, { responseType: 'blob' });
export const adminViewVersionImageUrl = (chatId, number) =>
  `/api/admin/chats/${chatId}/view-versions/${number}/image`;
export const getAdminViewVersionThumbnail = (chatId, number) =>
  api.get(`/admin/chats/${chatId}/view-versions/${number}/thumbnail`);
export const getAdminUsers = () => api.get('/admin/users');
export const getAdminUser = (userId) => api.get(`/admin/users/${userId}`);
export const createAdminUser = (username, password, language) =>
  api.post('/admin/users', { username, password, language });
export const updateAdminUser = (userId, data) => api.patch(`/admin/users/${userId}`, data);

// Spending of everyone or one user, and the tags that split it (ADR 0093).
export const getAdminUsage = ({ since, until, tz, userId } = {}) =>
  api.get('/admin/usage', { params: { since, until, tz, user_id: userId } });
export const saveUsageTag = (tag) => (tag.id
  ? api.put(`/admin/usage/tags/${tag.id}`, tag)
  : api.post('/admin/usage/tags', tag));
export const deleteUsageTag = (tagId) => api.delete(`/admin/usage/tags/${tagId}`);

// Current user's settings, usage report and password
export const getUserSettings = () => api.get('/users/me/settings');

export const updateUserSettings = (data) => api.patch('/users/me/settings', data);

export const getUserUsage = ({ days, allTime, tz } = {}) =>
  api.get('/users/me/usage', {
    params: { days, all_time: allTime || undefined, tz },
  });

export const changePassword = (currentPassword, newPassword) =>
  api.post('/auth/change-password', {
    current_password: currentPassword,
    new_password: newPassword,
  });

// Process message
export const processMessage = (chatId, content, inputResponse = {}) =>
  api.post(`/chat/${chatId}/process`, {
    message: { content },
    ...inputResponse,
  });

export const uploadGraphML = async (chatId, file) => {
  const formData = new FormData();
  formData.append('file', file);

  return api.post(`/chat/${chatId}/upload`, formData, {
    headers: {
      'Content-Type': undefined
    }
  });
};

export default api;

export const getModelPolicy = () => api.get('/admin/models');
export const saveModelPolicy = (body) => api.put('/admin/models', body);
export const diagnoseModel = (action, provider, model) =>
  api.post(`/admin/models/${action}`, { provider, model }, { retryCount: RETRY_COUNT });
