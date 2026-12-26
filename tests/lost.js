// The page when the monitor disappears, and the hover on the speed chart.
const pw = require(process.env.PLAYWRIGHT || "playwright-core");      // PLAYWRIGHT=<folder of the package> if it isn't installed here
(async () => {
  const b = await pw.firefox.launch(), p = await b.newPage({viewport: {width: 1280, height: 800}});
  await p.clock.install();
  await p.goto("http://127.0.0.1:18081/"); await p.waitForSelector("#rows .row");
  const box = await p.locator("#plot").boundingBox();
  await p.mouse.move(box.x + box.width * 0.6, box.y + 80);
  console.log("tip:", await p.textContent("#tip"), "| visible", await p.isVisible("#tip"));
  await p.route("**/api/**", r => r.abort());
  for (let i = 0; i < 7; i++) { await p.clock.fastForward(10000); await p.waitForTimeout(120); }
  console.log("gone:", (await p.innerText("#hero")).replace(/\s+/g, " "), "| class", await p.getAttribute("#hero", "class"));
  await p.unroute("**/api/**"); await p.clock.fastForward(10000); await p.waitForTimeout(500);
  console.log("back:", (await p.innerText("#hero")).replace(/\s+/g, " "));
  await b.close();
})();
