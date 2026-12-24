import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

const graphml = readFileSync(new URL('../../sample_data/karate_club.graphml', import.meta.url), 'utf8');

const drop = async (page, name, content) => {
  const dataTransfer = await page.evaluateHandle(([fileName, text]) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], fileName));
    return transfer;
  }, [name, content]);
  const panel = page.getByTestId('network-graph-panel');
  await panel.dispatchEvent('dragover', { dataTransfer });
  await expect(page.getByText('Drop the GraphML file to upload it')).toBeVisible();
  await panel.dispatchEvent('drop', { dataTransfer });
};

test('scroll to the last sample, then drop a GraphML file', async ({ page }, testInfo) => {
  page.on('pageerror', error => { throw error; });
  await page.setViewportSize({ width: page.viewportSize().width, height: 600 });
  await page.goto('/register');
  await page.getByLabel('Username', { exact: true }).fill(`e2e-drop-${Date.now()}-${testInfo.project.name}`);
  await page.getByLabel('Password', { exact: true }).fill('e2e-password-2026');
  await page.getByRole('button', { name: 'Create Account' }).click();
  await page.getByRole('link', { name: 'New Analysis' }).click();

  await page.getByText(/^More samples/).click();
  const chooser = page.locator('.network-chooser');
  await chooser.hover();
  await page.mouse.wheel(0, 5000);
  await expect(chooser.locator('.network-chooser__sample').last()).toBeInViewport({ ratio: 0.9 });
  await page.mouse.wheel(0, -5000);
  await expect(page.getByText('Choose a network to explore')).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: testInfo.outputPath('chooser.png') });

  await drop(page, 'notes.csv', 'a,b');
  await expect(page.getByRole('alert')).toHaveText('Only .graphml or .xml files can be uploaded.');
  await drop(page, 'karate.graphml', graphml);
  await expect(page.getByTestId('network-graph').locator('circle')).toHaveCount(34);
});
