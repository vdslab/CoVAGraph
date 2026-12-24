import { useAuthStore } from '../../stores/authStore';
import { useSettingsStore } from '../../stores/settingsStore';

/** Bring this session up to date when an administrator changed their own account. */
export const applyToOwnAccount = (account) => {
  const { user, setUserLanguage } = useAuthStore.getState();
  if (user?.id !== account.id) return;
  setUserLanguage(account.language);
  useSettingsStore.getState().fetchSettings({ force: true }).catch(() => {});
};
