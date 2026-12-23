// Run after python3 -m tests.demo <dir>. Playwright is only needed for this test.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

// Avoid silently picking up a different project's Playwright via NODE_PATH.
const localPlaywright = path.join(__dirname, 'node_modules', 'playwright');
if (!fs.existsSync(path.join(localPlaywright, 'package.json'))) {
  console.error('找不到本專案的 Playwright，請在專案根目錄執行 npm --prefix tests ci。');
  process.exit(1);
}
const { chromium } = require(localPlaywright);

const dir = path.resolve(process.argv[2]);
const screenshots = process.argv[3];
async function check(page, width, theme, language) {
  const english = language === 'en';
  const folder = english ? path.join(dir, 'en') : dir;
  const suffix = english ? '-en' : '';
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const external = [];
  page.on('request', req => { if (!req.url().startsWith('file:')) external.push(req.url()); });
  await page.goto(pathToFileURL(path.join(folder, 'demo.html')).href);
  const board = page.locator('#cr-inspection');
  async function capture(step) {
    assert.equal(await board.getAttribute('lang'), language);
    if (english) assert.doesNotMatch(await board.innerText(), /\p{Script=Han}/u);
    if (!screenshots || width !== 820 || theme !== 'light') return;
    assert.equal(await board.locator('.cr-board').evaluate(el => getComputedStyle(el).backgroundColor),
                 'rgb(255, 255, 255)');
    await page.mouse.move(0, 0);
    await board.screenshot({path: path.join(screenshots, 'review-' + step + suffix + '.png')});
  }
  const click = selector => board.locator(selector).first().click();
  const overflow = () => board.evaluate(el => el.scrollWidth > el.clientWidth);
  const selected = () => board.locator('article input:checked').count();
  const draft = board.locator('.cr-letter');
  const first = english ? 'R1 (P1 Important)' : 'R1（P1 重要）';
  const third = english ? 'R3 (P2 Suggested fix)' : 'R3（P2 建議修正）';
  assert.equal(await board.locator('article').count(), 3);
  assert.deepEqual(await board.locator('.cr-id').allInnerTexts(), ['R1', 'R2', 'R3']);
  assert.deepEqual(await board.locator('.cr-level').allInnerTexts(), english
    ? ['P1 Important', 'P2 Suggested fix', 'P2 Suggested fix']
    : ['P1 重要', 'P2 建議修正', 'P2 建議修正']);
  assert.ok((await board.locator('article input').nth(2).getAttribute('aria-label')).includes(third));
  assert.equal(await board.locator('.cr-detail:visible').count(), 1);
  assert.equal(await selected(), 0);
  assert.equal(await board.locator('.cr-send').isVisible(), false);
  assert.equal(await board.locator('.cr-tell').first().innerText(), english ? 'Show example' : '舉個例子');
  assert.equal(await board.locator('.cr-source').first().innerText(), english ? 'Show evidence' : '看證據');
  await click('.cr-tell');
  await click('.cr-source');
  assert.match(await board.locator('pre').first().textContent(), /return price/);
  assert.equal(await overflow(), false);
  assert.match(await board.locator('.cr-example').first().innerText(), english ? /\$10/ : /120 元/);
  await capture('findings');
  await click('.cr-single');
  assert.ok((await draft.innerText()).includes((english ? 'Fix only finding ' : '只修 ') + first));
  assert.equal(await selected(), 0);
  await click('.cr-back');
  await click('.cr-all');
  assert.equal(await selected(), 3);
  await board.locator('article input').nth(1).uncheck();
  assert.equal(await selected(), 2);
  await click('.cr-toggle');
  await click('.cr-combine');
  const paragraphs = await draft.locator('p').allInnerTexts();
  assert.ok(paragraphs[0].startsWith(first));
  assert.ok(paragraphs[3].startsWith(third));
  assert.ok(paragraphs.at(-1).includes(first + (english ? ' and ' : '、') + third));
  assert.doesNotMatch(await draft.innerText(), /delivery|免運|R2/);
  assert.equal(await overflow(), false);
  await capture('handoff');
  await click('article input');
  assert.equal(await draft.isVisible(), false);
  await board.locator('.cr-toggle').nth(2).press('Enter');
  assert.equal(await board.locator('.cr-detail:visible').count(), 1);
  await page.goto(pathToFileURL(path.join(folder, 'recheck.html')).href);
  assert.match(await board.locator('h2').innerText(), english ? /Both fixes verified/ : /局部複查未發現問題/);
  const outcomes = await board.locator('.cr-outcomes > div').allInnerTexts();
  assert.deepEqual(outcomes.map(line => line.split(' · ')[0]), [first, third]);
  assert.match(await board.locator('.cr-cheer').innerText(), english ? /\$10/ : /120 元/);
  assert.equal(await overflow(), false);
  assert.match(await board.locator('.cr-advice').innerText(), english ? /delivery fee issue is still open/ : /免運.*仍待處理/);
  await capture('recheck');
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
}
async function hostTest(page) {
  const fragment = fs.readFileSync(path.join(dir, 'demo-inline.html'), 'utf8');
  await page.setContent('<script>window.events=[];window.openai={' +
    'sendFollowUpMessage: async m=>events.push(m),setWidgetState:async()=>{}};</script>'+fragment);
  await page.locator('.cr-source').first().click();
  await page.locator('.cr-open').first().click();
  assert.match(await page.evaluate(()=>events[0].prompt), /R1（P1 重要）.*只查看/);
  await page.locator('.cr-all').click();
  await page.locator('article input').nth(1).uncheck();
  await page.locator('.cr-combine').click();
  await page.locator('.cr-back').click();
  assert.equal(await page.evaluate(()=>events.length), 1);
  await page.locator('.cr-combine').click();
  await page.locator('.cr-send').click();
  assert.equal(await page.evaluate(()=>events.length), 2);
  assert.match(await page.evaluate(()=>events[1].prompt), /只修 R1（P1 重要）、R3（P2 建議修正）/);
  assert.equal(await page.evaluate(()=>events[1].prompt),await page.locator('.cr-letter p').last().innerText());
  assert.doesNotMatch(await page.evaluate(()=>events[1].prompt), /latte|cart\.py|拿鐵/);
}
(async () => {
  const browser = await chromium.launch({channel: process.env.CHROME_CHANNEL || undefined});
  try {
    if (screenshots) fs.mkdirSync(screenshots, {recursive: true});
    for (const width of [320, 736, 820]) {
      for (const theme of ['light','dark']) {
        for (const language of ['zh-Hant', 'en']) {
          const page=await browser.newPage({viewport:{width,height:970},deviceScaleFactor:2,colorScheme:theme});
          page.setDefaultTimeout(3500);
          await check(page,width,theme,language);
          await page.close();
        }
      }
    }
    await hostTest(await browser.newPage());
    console.log('中英文各 6 種版面、離線操作與模擬交辦驗證通過');
  } finally {
    await browser.close();
  }
})().catch(e=>{ console.error(e); process.exitCode=1; });
