// Run with Node and Playwright installed outside the application, see report.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

(async () => {
  const base = process.env.DOCUMIND_URL || 'http://127.0.0.1:3000';
  const out = process.env.DOCUMIND_REPORT_DIR || path.resolve('output/playwright/documind-smoke');
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
  const results = [], diagnostics = [];
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  page.on('pageerror', error => diagnostics.push({ type: 'pageerror', message: error.message }));
  page.on('console', msg => { if (msg.type() === 'error') diagnostics.push({ type: 'console', message: msg.text() }); });
  page.on('response', response => { if (response.url().includes('/api/') && response.status() >= 400) diagnostics.push({ type: 'http', status: response.status(), url: response.url() }); });
  async function check(id, description, expected, fn, target = page) {
    const start = Date.now(); let status = 'PASS', actual = 'Expected assertions passed.';
    try { await fn(); } catch (error) { status = 'FAIL'; actual = String(error.message).slice(0, 500); }
    const screenshot = `${id}.png`;
    await target.screenshot({ path: path.join(out, screenshot), fullPage: true }).catch(() => {});
    results.push({ id, description, expected, actual, status, durationMs: Date.now() - start, screenshot });
  }
  await check('AUTH-01', 'Anonymous login page', 'Login form is visible.', async () => { await page.goto(base); await page.getByRole('button', { name: 'Enter workspace' }).waitFor(); });
  await check('AUTH-02', 'Password visibility toggle', 'Password switches to text and back.', async () => { await page.getByRole('button', { name: 'Show password' }).click(); assert.equal(await page.locator('#login-password').getAttribute('type'), 'text'); await page.getByRole('button', { name: 'Hide password' }).click(); assert.equal(await page.locator('#login-password').getAttribute('type'), 'password'); });
  await check('AUTH-03', 'Registration mismatch', 'Mismatched passwords are rejected.', async () => { await page.getByRole('button', { name: 'Create account' }).click(); await page.getByLabel('Your name').fill('QA'); await page.getByLabel('Email address').fill('qa@example.com'); await page.locator('#login-password').fill('password123'); await page.getByLabel('Confirm password').fill('password456'); await page.getByRole('button', { name: 'Create your workspace' }).click(); await page.getByRole('alert').getByText('Your passwords do not match.').waitFor(); });
  await check('AUTH-04', 'Incorrect credentials', 'Sign in rejects incorrect credentials.', async () => { await page.getByRole('button', { name: 'Sign in', exact: true }).click(); await page.getByLabel('Email address').fill('missing-test-account@example.com'); await page.locator('#login-password').fill('not-a-valid-password'); await page.getByRole('button', { name: 'Enter workspace' }).click(); await page.getByRole('alert').getByText('Invalid email or password').waitFor({ timeout: 15000 }); });
  const mobile = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const mp = await mobile.newPage();
  await check('UI-01', 'Mobile login viewport', 'Form is visible without horizontal page overflow.', async () => { await mp.goto(base); await mp.getByRole('button', { name: 'Enter workspace' }).waitFor(); const size = await mp.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]); assert.ok(size[0] <= size[1], `scroll width ${size[0]} exceeds ${size[1]}`); }, mp);
  if (process.env.DOCUMIND_TEST_EMAIL && process.env.DOCUMIND_TEST_PASSWORD) {
    await check('AUTH-05', 'Valid login', 'Workspace opens for a valid test account.', async () => { await page.getByLabel('Email address').fill(process.env.DOCUMIND_TEST_EMAIL); await page.locator('#login-password').fill(process.env.DOCUMIND_TEST_PASSWORD); await page.getByRole('button', { name: 'Enter workspace' }).click(); await page.getByRole('navigation', { name: 'Main navigation' }).waitFor({ timeout: 20000 }); });
    await check('NAV-01', 'Research workspace', 'Research mode opens.', async () => { await page.getByRole('button', { name: 'Research', exact: false }).first().click(); await page.getByText('Research workspace', { exact: false }).first().waitFor(); });
    await check('NAV-02', 'Reliability center', 'Reliability center opens.', async () => { await page.getByRole('button', { name: 'Evidence & reliability' }).click(); await page.getByText('Reliability Center', { exact: true }).waitFor(); });
    await check('NAV-03', 'Media analysis', 'Media analysis opens.', async () => { await page.getByRole('button', { name: 'Media analysis' }).click(); await page.getByText('Media Verification', { exact: true }).waitFor(); });
    await check('AUTH-06', 'Logout', 'Sign out returns to login.', async () => { await page.getByRole('button', { name: /Sign out/i }).first().click(); await page.getByRole('button', { name: 'Enter workspace' }).waitFor(); });
  } else results.push({ id: 'AUTH-05+', status: 'BLOCKED', actual: 'DOCUMIND_TEST_EMAIL and DOCUMIND_TEST_PASSWORD not provided.' });
  fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify({ base, results, diagnostics }, null, 2));
  console.log(JSON.stringify({ results, diagnostics }, null, 2));
  await browser.close();
  if (results.some(result => result.status === 'FAIL')) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
