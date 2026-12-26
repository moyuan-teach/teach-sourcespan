// Optional UI smoke test. Run from the repository root with Playwright installed.
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {chromium} = require('playwright');

async function main() {
  const proc = spawn(process.env.PYTHON || 'python3', ['-m', 'sourcespan', 'demo', '--port', '0'],
    {stdio: ['ignore', 'pipe', 'inherit']});
  let browser;
  try {
    const [line] = await Promise.race([
      once(proc.stdout, 'data'), once(proc, 'exit').then(() => { throw Error('demo startup failed'); })
    ]);
    const url = line.toString().match(/http:\/\/127\.0\.0\.1:\d+\//)[0];
    browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE_PATH});
    const page = await browser.newPage({viewport: {width: 1350, height: 860}});
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('dialog', dialog => dialog.accept());
    // A local font override can be used in headless CI without CJK fonts.
    const font = process.env.NOTO_SANS_SC_DIR;
    if (font) {
      const css = fs.readFileSync(path.join(font, 'index.css'), 'utf8');
      await page.route(url + 'app.css', async route => {
        const response = await route.fetch();
        await route.fulfill({response, body: await response.text() + css +
          '\nbody,button,input,select,textarea{font-family:system-ui,"Noto Sans SC Variable",sans-serif}' +
          '\ncode,.mono,#cases{font-family:monospace,"Noto Sans SC Variable"}'});
      });
      await page.route(url + 'files/*.woff2', route =>
        route.fulfill({path: path.join(font, 'files', path.basename(route.request().url()))}));
    }
    const shot = async name => {
      await page.evaluate(() => document.fonts.ready);
      assert.equal(await page.evaluate(() => document.body.scrollWidth > window.innerWidth), false);
      if (process.env.SHOT_DIR) await page.screenshot({
        path: path.join(process.env.SHOT_DIR, name + '.png'), fullPage: true
      });
    };
    const visible = text => page.getByText(text, {exact: false}).first().waitFor();
    const tab = key => page.click('[data-page="' + key + '"]');
    const switchTo = async persona => {
      await page.selectOption('#persona', persona);
      await page.locator('.answer').first().waitFor();
    };
    await page.goto(url);
    assert.match(await page.title(), /^SourceSpan /);
    await page.waitForSelector('.reference');
    await shot('workbench');
    await page.getByText('定位原文').click();
    assert.match(await page.textContent('mark'), /7 天/);
    await page.keyboard.press('Escape');
    await switchTo('lin');
    await page.click('#samples button:text("退货仓编码")');
    await visible('EAST-29');
    await switchTo('wei');
    assert.equal(await page.locator('#create').isVisible(), false);
    assert.doesNotMatch(await page.textContent('body'), /EAST-29/);
    await page.click('#samples button:text("退货仓编码")');
    await visible('已拒答');
    await switchTo('orbit');
    await visible('30 天');
    await switchTo('editor');
    await tab('evaluation');
    await page.click('#evaluate button');
    await visible('5/5');
    await shot('evaluation');
    await tab('history');
    await page.click('#drill');
    await visible('回滚成功');
    await page.click('#create');
    await page.fill('#key', 'ui-doc');
    await page.fill('#title', '<b>新手指南</b>');
    await page.fill('#text', '🙂\n\n欢迎来到罗马。');
    await page.click('#edit .primary');
    await page.click('#documents button:has-text("新手指南")');
    assert.equal(await page.locator('#viewerTitle b').count(), 0);
    await page.click('#revise');
    await page.fill('#text', '修订版，去佛罗伦萨。');
    await page.click('#edit .primary');
    await page.waitForSelector('#documents button:has-text("新手指南"):has-text("v2")');
    await page.click('#documents button:has-text("新手指南")');
    await page.click('#revise');
    await page.click('#delete');
    await page.waitForSelector('#documents button:has-text("新手指南")', {state: 'detached'});
    await tab('history');
    await page.locator('#versions .entry').filter({hasText: '新手指南</b> · v1'}).getByText('恢复').click();
    await page.waitForSelector('#documents button:has-text("新手指南"):has-text("v4")');
    await page.waitForSelector('#notice', {state: 'hidden', timeout: 7000});
    await tab('ask');
    await page.setViewportSize({width: 390, height: 844});
    await page.click('#samples button:text("退款申请")');
    await page.waitForSelector('.reference');
    await shot('mobile');
    await tab('traces');
    await page.waitForSelector('#requests .entry');
    assert.deepEqual(errors, []);
    console.log('Browser verified: citations, access control, recovery, eval, lifecycle, mobile');
  } finally {
    if (proc.exitCode === null) proc.kill('SIGTERM');
    await browser?.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
