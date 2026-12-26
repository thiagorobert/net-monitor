// node tests/shots.js <out folder> [name filter] [firefox|webkit]: pictures of the preview states.
const pw = require(process.env.PLAYWRIGHT || "playwright-core");      // PLAYWRIGHT=<folder of the package> if it isn't installed here
const out = process.argv[2], want = process.argv[3] || "", engine = process.argv[4] || "firefox";
const states = {fine: 18081, down: 18082, slowping: 18083, slowspeed: 18084, noclock: 18085, nocable: 18086, moved: 18087};
const sizes = {phone: [390, 844, 2], desktop: [1280, 800, 1]};
(async () => {
  const b = await pw[engine].launch();
  const jobs = [];
  for (const [s, port] of Object.entries(states)) for (const [z, [w, h, k]] of Object.entries(sizes)) for (const mode of ["light", "dark"]) {
    const name = `${s}-${z}-${mode}`;
    if (want && !new RegExp(want).test(name)) continue;
    jobs.push(async () => {
      const c = await b.newContext({viewport: {width: w, height: h}, deviceScaleFactor: k, colorScheme: mode, hasTouch: z === "phone"});
      const p = await c.newPage(), bad = [];
      p.on("console", m => { if (m.type() === "error") bad.push(m.text()); });
      p.on("pageerror", e => bad.push(String(e)));
      p.on("request", r => { if (!r.url().startsWith(`http://127.0.0.1:${port}/`)) bad.push("outside request: " + r.url()); });
      await p.goto(`http://127.0.0.1:${port}/`);
      await p.waitForSelector("#rows .row", {timeout: 15000});
      const wide = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      await p.screenshot({path: `${out}/${name}.png`, fullPage: true});
      console.log(name, "|", (await p.textContent("#hero")).trim().replace(/\s+/g, " "), "| too wide by", wide, bad.length ? "| ERRORS " + bad.join("; ") : "");
      await c.close();
    });
  }
  await Promise.all([0, 1, 2, 3].map(async () => {         // four pages at a time
    for (let j; (j = jobs.shift());) await j().catch(e => console.log("FAILED", e.message.split("\n")[0]));
  }));
  await b.close();
})();
