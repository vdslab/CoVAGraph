import '@testing-library/jest-dom';
import { beforeEach } from 'vitest';
import { setLanguage } from './i18n';

// jsdom implements no scrolling at all, so the chat panel's "follow the
// conversation" effect would throw on mount in every test that renders it.
if (!Element.prototype.scrollTo) {
  Element.prototype.scrollTo = function scrollTo() {};
}

// Each test starts with English screens (ADR 0085); one about the Japanese
// screens calls `setLanguage('ja')`.
beforeEach(() => setLanguage('en'));
