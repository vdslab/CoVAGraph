import { expect, test } from '@playwright/test';

test('administrator can enable Opus and choose one allowed default', async ({ page }, testInfo) => {
  const errors = [];
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push(msg.text()); });
  page.on('pageerror', (error) => errors.push(error.message));
  const providers = [
    { id: 'google', label: 'Google Gemini', models: [
      { id: 'gemini-helium', label: 'Gemini Helium', enabled: true, default: true },
    ] },
    { id: 'anthropic', label: 'Anthropic Claude', models: [
      { id: 'claude-opus-5-5', label: 'Claude Opus 5.5', enabled: false, default: false },
      { id: 'claude-sonnet-5-5', label: 'Claude Sonnet 5.5', enabled: true, default: false },
    ] },
  ];
  let saved;
  await page.route('**/api/auth/session', (route) =>
    route.fulfill({ json: { id: 1, username: 'researcher', is_admin: true } }));
  await page.route('**/api/chat/providers', (route) => route.fulfill({ json: providers }));
  await page.route('**/api/admin/models', (route) => {
    if (route.request().method() === 'PUT') saved = route.request().postDataJSON();
    return route.fulfill({ json: { source: 'environment', providers } });
  });
  await page.goto('/admin/models');
  const allow = page.getByLabel('Allow Claude Opus 5.5');
  const select = page.getByLabel('Default Claude Opus 5.5');
  const save = page.getByRole('button', { name: 'Save changes' });
  await expect(select).toBeDisabled();
  await allow.check();
  await select.check();
  await allow.uncheck();
  await expect(save).toBeDisabled();
  await allow.check();
  await select.check();
  await save.click();
  await expect(page.getByText('Saved for all users.')).toBeVisible();
  expect(saved.default).toEqual(['anthropic', 'claude-opus-5-5']);
  expect(saved.allowed).toContainEqual(saved.default);
  await page.screenshot({ path: testInfo.outputPath('models.png') });
  expect(errors).toEqual([]);
});
