// Structural tests for the served files.
//
//   node --test dashboard/test/
//
// There is no browser here, so index.html is checked as text. Every check is
// a small function over a document string; the last test in this file runs
// each of them against a hostile document and requires it to complain, so no
// check can pass because it never looks at anything.

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { checkPublicAsset } from '../../plugin/test/public-asset.mjs';

const DIR = new URL('../', import.meta.url);
const read = (name) => readFileSync(new URL(name, DIR), 'utf8');

const HTML = read('index.html');
const APP_JS = read('app.js');
const LIB_JS = read('lib.js');
const CSS = read('app.css');
const MOCK = read('dev/mock.mjs');

// One tag at a time, tolerating ">" inside a quoted attribute value.
const TAG = /<([a-zA-Z][a-zA-Z0-9-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/g;

function tags(html) {
  const out = [];
  for (const match of html.matchAll(TAG)) {
    out.push({ name: match[1].toLowerCase(), attrs: match[2], raw: match[0], end: match.index + match[0].length });
  }
  return out;
}

function attr(attrs, name) {
  const m = attrs.match(new RegExp(`\\s${name}\\s*=\\s*"([^"]*)"`, 'i'));
  return m ? m[1] : null;
}

/* ---- the checks --------------------------------------------------------- */

// No doctype is quirks mode, where this page's own CSS is interpreted by
// rules nobody wrote it against. It has to be the first bytes of the file.
function missingDoctype(html) {
  return /^<!doctype html>/i.test(html) ? [] : ['no <!DOCTYPE html> to open the document'];
}

// The CSP is `script-src 'self'`: every script must be a fetched file.
function inlineScripts(html) {
  return tags(html)
    .filter((t) => t.name === 'script' && attr(t.attrs, 'src') === null)
    .map((t) => `inline script: ${t.raw}`);
}

// `style-src 'self'` blocks style attributes parsed from markup.
function styleAttributes(html) {
  return tags(html)
    .filter((t) => /\sstyle\s*=/i.test(t.attrs))
    .map((t) => `style attribute: ${t.raw}`);
}

// An on* attribute is an inline script by another name.
function eventAttributes(html) {
  return tags(html)
    .filter((t) => /\son[a-z]+\s*=/i.test(t.attrs))
    .map((t) => `event handler attribute: ${t.raw}`);
}

function imagesWithoutAlt(html) {
  return tags(html)
    .filter((t) => t.name === 'img' && attr(t.attrs, 'alt') === null)
    .map((t) => `image without alt: ${t.raw}`);
}

// Every control needs an id and a <label for> pointing at it.
function controlsWithoutLabel(html) {
  const all = tags(html);
  const labelled = new Set(
    all.filter((t) => t.name === 'label').map((t) => attr(t.attrs, 'for')).filter(Boolean),
  );
  const problems = [];
  for (const t of all) {
    if (!['input', 'select', 'textarea'].includes(t.name)) continue;
    const id = attr(t.attrs, 'id');
    if (!id) problems.push(`control without id: ${t.raw}`);
    else if (!labelled.has(id)) problems.push(`control without label: ${t.raw}`);
  }
  return problems;
}

// This dashboard names buttons, links and labels with direct text. Require
// that simple convention, including in templates, without guessing at the
// computed accessibility tree of arbitrary markup.
function navigationProblems(html) {
  const issues = [];
  for (const { name, attrs, raw, end } of tags(html)) {
    if (/\stabindex\s*=\s*["']?\s*\+?0*[1-9]/i.test(attrs)) issues.push(`positive tabindex: ${raw}`);
    if (!['a', 'button', 'label'].includes(name)) continue;
    const text = html.slice(end, html.indexOf('<', end)).replace(/&(?:nbsp|#160|#xa0);/gi, '');
    if (!text.trim() || /\saria-hidden\s*=\s*["']?true/i.test(attrs)) issues.push(`missing name: ${raw}`);
  }
  return issues;
}

// index.html may reference exactly the two files the server serves beside it.
function assetReferences(html) {
  const refs = [];
  for (const t of tags(html)) {
    if (t.name === 'link') refs.push(attr(t.attrs, 'href'));
    if (t.name === 'script') refs.push(attr(t.attrs, 'src'));
  }
  return refs.filter(Boolean);
}

// Nothing may reach off-origin, and nothing may build DOM from a string.
const FORBIDDEN_JS = [
  'innerHTML',
  'outerHTML',
  'insertAdjacentHTML',
  'document.write',
  'eval(',
  'new Function',
  'cssText',
  ".setAttribute('style'",
  '.setAttribute("style"',
  '.style.',
  'http://',
  'https://',
];

function forbiddenPatterns(source, needles) {
  return needles.filter((needle) => source.includes(needle)).map((needle) => `forbidden: ${needle}`);
}

// A guard that reads field names out of the source must not be satisfied by
// the comment that explains them. Stripping `//` to end of line is safe here
// only because the test above proves no `://` survives in these files.
function stripComments(source) {
  return source.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/\/\/[^\n]*/g, '');
}

const missingNames = (source, names) => names.filter((name) => !source.includes(name));
const presentNames = (source, names) => names.filter((name) => source.includes(name));

function providerHits(sources, needles) {
  const hits = [];
  for (const [name, source] of Object.entries(sources)) {
    for (const needle of needles) {
      if (source.toLowerCase().includes(needle)) hits.push(`${name}: ${needle}`);
    }
  }
  return hits;
}

/* ---- index.html --------------------------------------------------------- */

test('index.html: opens with a doctype, so the page is never in quirks mode', () => {
  assert.deepEqual(missingDoctype(HTML), []);
  assert.ok(HTML.startsWith('<!DOCTYPE html>\n<html lang="en">\n<meta charset="utf-8">'));
});

test('index.html: no inline script', () => {
  assert.deepEqual(inlineScripts(HTML), []);
});

test('index.html: no style attribute', () => {
  assert.deepEqual(styleAttributes(HTML), []);
});

test('index.html: no on* event handler attribute', () => {
  assert.deepEqual(eventAttributes(HTML), []);
});

test('index.html: every image carries alt text', () => {
  assert.deepEqual(imagesWithoutAlt(HTML), []);
});

test('index.html: every form control has a label', () => {
  assert.deepEqual(controlsWithoutLabel(HTML), []);
  // The page really does have controls, so the check above had work to do.
  const controls = tags(HTML).filter((t) => ['input', 'select', 'textarea'].includes(t.name));
  assert.equal(controls.length, 1);
});

test('links, buttons and labels have names and navigation follows document order', () => {
  assert.deepEqual(navigationProblems(HTML), []);
  for (const tag of ['button', 'label', 'a']) {
    for (const empty of ['<!-- name -->', '&nbsp;', '&#160;', '&#xA0;']) {
      assert.equal(navigationProblems(`<${tag}>${empty}</${tag}>`).length, 1);
    }
    assert.equal(navigationProblems(`<${tag} aria-hidden="true">Text</${tag}>`).length, 1);
  }
  for (const value of ['1', "'+2'", '"03"']) {
    assert.equal(navigationProblems(`<div tabindex=${value}>`).length, 1);
  }
  assert.deepEqual(navigationProblems('<a tabindex="0">Next</a><button tabindex="-1">Back</button>'), []);
});

test('scan all shipped dashboard scripts for credential literals', () => {
  const scripts = readdirSync(DIR).filter((file) => file.endsWith('.js'));
  assert.ok(scripts.includes('app.js') && scripts.includes('lib.js'));
  for (const file of scripts) checkPublicAsset(file, read(file));
});

test('index.html: exactly the three asset paths the server serves', () => {
  assert.deepEqual(assetReferences(HTML), ['/app.css', '/lib.js', '/app.js']);
  assert.ok(HTML.includes('<link rel="stylesheet" href="/app.css">'));
  assert.ok(HTML.includes('<script type="module" src="/app.js"></script>'));
  // lib.js is app.js's one import. Declared here, the browser fetches it
  // beside app.js instead of after it: one round trip fewer to first render,
  // on the same origin `script-src 'self'` already allows.
  assert.ok(HTML.includes('<link rel="modulepreload" href="/lib.js">'));
  assert.ok(HTML.indexOf('modulepreload') < HTML.indexOf('src="/app.js"'));
});

// The Install page names the plugin as its directory lists it and the
// controls as the plugin labels them, and asks nothing of one provider.
test('index.html: the install steps use the listing name and the current control names', () => {
  const manifest = JSON.parse(readFileSync(new URL('../../manifest.json', import.meta.url), 'utf8'));
  assert.ok(HTML.includes(`search for\n        <strong>${manifest.name}</strong>`));
  assert.ok(HTML.includes('use Setup or recover'));
  assert.ok(!/search for <strong>Obsync<\/strong>|First-time setup|service-token/.test(HTML));
});

// The edge note sends an operator to the plugin row that carries a proxy's
// credentials (#201). The row's name is read out of the plugin, so a rename on
// either side fails here instead of sending a reader to a setting that is not
// there, and the note keeps no provider's product term for it.
test('index.html: the edge note names the plugin row by the name the plugin shows', () => {
  const settings = readFileSync(new URL('../../plugin/src/ui/settings.ts', import.meta.url), 'utf8');
  const row = settings.match(/name: "(Custom request headers)",/);
  assert.ok(row, 'the plugin shows no "Custom request headers" row');
  assert.ok(HTML.includes(`add them to the device's ${row[1].toLowerCase()} before`));
});

test('index.html: no off-origin reference beyond the SVG namespace', () => {
  const urls = HTML.match(/https?:\/\/[^"'\s>]+/g) || [];
  assert.deepEqual(urls, ['http://www.w3.org/2000/svg']);
});

// Both cookies the dashboard reads are `__Host-` names. The prefix is what
// makes the browser refuse one that is not Secure and host-bound, so the
// name IS the control and a rename back would be a silent downgrade.
test('lib.js reads the host-prefixed double-submit cookie and no other name', () => {
  assert.ok(LIB_JS.includes("const CSRF_COOKIE = '__Host-obsync_csrf'"));
  const bare = stripComments(`${APP_JS}${LIB_JS}`).match(/(?<!__Host-)obsync_csrf/g) || [];
  assert.deepEqual(bare, [], 'no unprefixed cookie name survives in the shipped code');
});

// The recovery notice and sign-out-everywhere used to be pinned here as
// source substrings. They are behaviours now, driven through app.js itself in
// app.test.mjs, because every one of those substrings survived a mutation
// that broke the control it was standing in for. What is still pinned from
// here is that the ids exist in index.html, which the id scan below does for
// every id app.js reaches.

test('index.html: one section per route, plus sign-in', () => {
  for (const name of ['overview', 'devices', 'pairing', 'storage', 'install', 'logs']) {
    assert.ok(HTML.includes(`id="page-${name}"`), `missing section for ${name}`);
    assert.ok(HTML.includes(`href="#${name}"`), `missing nav link for ${name}`);
  }
  assert.ok(HTML.includes('id="page-signin"'));
});

test('index.html: a symbol exists for every platform glyph app.js can ask for', () => {
  for (const id of ['g-ios', 'g-ipados', 'g-android', 'g-macos', 'g-windows', 'g-linux', 'g-device']) {
    assert.ok(HTML.includes(`<symbol id="${id}"`), `missing symbol ${id}`);
  }
});

/* ---- app.js and lib.js --------------------------------------------------- */

test('app.js: imports lib.js and nothing else', () => {
  const imports = APP_JS.match(/^import .*$/gm) || [];
  assert.deepEqual(imports, ["import * as L from './lib.js';"]);
});

test('lib.js: imports nothing at all', () => {
  assert.deepEqual(LIB_JS.match(/^import .*$/gm), null);
});

test('app.js and lib.js: no string-to-DOM, no CSSOM style write, no remote URL', () => {
  assert.deepEqual(forbiddenPatterns(APP_JS, FORBIDDEN_JS), []);
  assert.deepEqual(forbiddenPatterns(LIB_JS, FORBIDDEN_JS), []);
});

test('app.css: no import and no remote asset', () => {
  assert.deepEqual(forbiddenPatterns(CSS, ['@import', 'url(', 'http://', 'https://']), []);
});

test('app.css: [hidden] outranks every class by ORDER, and the narrow table rows by specificity', () => {
  // An attribute selector weighs the same as a class selector, so `[hidden]`
  // hides `.banner`, `.tabs` and `.confirm` (all `display: flex`) only by
  // coming after the last `display:` outside a media block. The narrow block
  // gives `.grid tr` a display of its own with more weight, so it must hide
  // its own rows. `!important` did both jobs and is gone; this holds them.
  const rule = '[hidden] { display: none; }';
  const base = CSS.slice(0, CSS.indexOf('/* ---- wide'));
  assert.ok(base.includes('/* ---- logs'), 'the base section ends before the media blocks');
  const after = base.slice(base.indexOf(rule) + rule.length);
  assert.ok(base.includes(rule));
  assert.equal(after.includes('display:'), false, `a display rule follows [hidden]: ${after.trim().slice(0, 80)}`);
  assert.ok(CSS.includes('.grid tr[hidden] { display: none; }'));
  assert.ok(CSS.includes('.grid tbody[hidden] { display: none; }'), 'the narrow block shows every body: the revoked one hides itself (#247)');
  assert.equal(CSS.includes('!important'), false);
});

// There is no browser here, so nothing else would notice a typo in an id or
// a data-f name until the page ran. These three tests are that notice.
test('app.js: every element id it reaches for exists in index.html', () => {
  const ids = [...APP_JS.matchAll(/\bel\('([^']+)'\)/g)].map((m) => m[1]);
  assert.ok(ids.length > 15, `expected many id lookups, found ${ids.length}`);
  const missing = [...new Set(ids)]
    .filter((id) => !id.startsWith('page-'))
    .filter((id) => !HTML.includes(`id="${id}"`));
  assert.deepEqual(missing, []);
});

test('app.js: every data-f name it queries exists in a template', () => {
  const names = [...APP_JS.matchAll(/\bfield\([^,]+, '([^']+)'\)/g)].map((m) => m[1]);
  assert.ok(names.length > 25, `expected many field lookups, found ${names.length}`);
  const missing = [...new Set(names)].filter((name) => !HTML.includes(`data-f="${name}"`));
  assert.deepEqual(missing, []);
});

test('app.js: every template it clones exists in index.html', () => {
  const templates = [...APP_JS.matchAll(/\bclone\('([^']+)'\)/g)].map((m) => m[1]);
  assert.ok(templates.length > 4, `expected several templates, found ${templates.length}`);
  const missing = [...new Set(templates)].filter((id) => !HTML.includes(`<template id="${id}">`));
  assert.deepEqual(missing, []);
});

// The fold (#247) is a disclosure: it ships closed, names what it opens,
// and sits in the devices table itself, so its rows keep the table's columns.
test('the revoked devices ship folded: a hidden body in the devices table, and a closed toggle that controls it', () => {
  const table = HTML.slice(HTML.indexOf('id="devices-table"'), HTML.indexOf('</table>', HTML.indexOf('id="devices-table"')));
  assert.ok(table.includes('<tbody id="revoked-body" hidden></tbody>'), 'the revoked rows start hidden, in this table');
  assert.ok(table.includes('<tbody id="revoked-fold" hidden>'), 'and the fold row with them, until there is a count');
  assert.ok(table.includes('<button type="button" id="revoked-toggle" class="ghost" aria-expanded="false" aria-controls="revoked-body">Show</button>'));
  assert.ok(table.indexOf('id="devices-body"') < table.indexOf('id="revoked-fold"'), 'working devices first');
  assert.ok(table.indexOf('id="revoked-fold"') < table.indexOf('id="revoked-body"'), 'then the fold, then what it opens');
});

test('the devices table, its skeleton, and its history row agree on 11 columns', () => {
  const head = HTML.slice(HTML.indexOf('id="devices-table"'), HTML.indexOf('id="devices-body"'));
  assert.equal((head.match(/<th scope="col">/g) || []).length, 11);
  assert.ok(HTML.includes('<td colspan="11">'));
  assert.ok(APP_JS.includes('skeleton(body, 11, 3)'));
});

test('device removal ships both explicit choices and a hidden access-only confirmation, without key inputs', () => {
  const device = HTML.slice(HTML.indexOf('<template id="tpl-device">'), HTML.indexOf('<template id="tpl-history">'));
  assert.ok(device.includes('data-f="revoke-open">Remove device</button>'));
  assert.ok(device.includes('data-f="revoke-strong" aria-pressed="false">Revoke access and rotate keys (Recommended)</button>'));
  assert.ok(device.includes('data-f="revoke-access" aria-pressed="false">Revoke server access only</button>'));
  assert.ok(device.includes('data-f="revoke-do" hidden>Confirm server access only</button>'));
  assert.deepEqual(tags(device).filter((tag) => ['input', 'select', 'textarea', 'form'].includes(tag.name)), []);
});

// Every endpoint app.js calls, as the exact literal the mock must contain to
// route it: a table key for a GET, the path itself for a fixed mutation, and
// the anchored tail of the matching regex for a mutation with an id in it.
function mockRouteMarkers(appJs) {
  const markers = [];
  // Bounded to one line, or a function declaration would swallow the next
  // template literal in the file and report a route nobody calls.
  for (const m of appJs.matchAll(/\b(get|request|runJob)\([^`\n]*`\$\{ADMIN\}([^`]+)`/g)) {
    const path = m[2].split('?')[0];
    if (m[1] === 'get') markers.push(`'GET ${path}'`);
    else if (path.includes('${')) markers.push(`${path.slice(path.lastIndexOf('/'))}$`);
    else markers.push(`'${path}'`);
  }
  for (const m of appJs.matchAll(/get\('(\/v1\/[a-z/]+)'\)/g)) markers.push(`'${m[1]}'`);
  return [...new Set(markers)];
}

const missingMockRoutes = (appJs, mockJs) =>
  mockRouteMarkers(appJs).filter((marker) => !mockJs.includes(marker));

// The mock is only useful while it answers what the page actually asks for.
test('dev/mock.mjs answers every endpoint app.js calls', () => {
  const markers = mockRouteMarkers(APP_JS);
  assert.ok(markers.length >= 9, `expected the whole admin surface, found ${markers.join(', ')}`);
  assert.deepEqual(missingMockRoutes(APP_JS, MOCK), []);
});

test('dev/mock.mjs does not advertise retired plugin byte routes', () => {
  for (const route of ['/v1/plugin/bundle', '/v1/plugin/styles']) {
    assert.equal(MOCK.includes(route), false, route);
  }
});

// The <gc> and <scrub> summaries and the storage scrub object, field for
// field, as docs/protocol.md pins them under "Dashboard (admin) API". The
// second half is the half that matters: these are the names this lane read
// before the contract was written down, and nothing else would notice them
// coming back.
test('app.js reads the pinned admin field names and none of the old ones', () => {
  const pinned = [
    'chunks_collected',
    'bytes_collected',
    'chunks_retained',
    'chunks_verified',
    'bytes_verified',
    'mismatches',
    'quarantined',
    'complete_pass',
    'rate_bytes_per_sec',
    'versions_per_hour',
  ];
  // Comments stripped: the sentence explaining a field must not stand in for
  // the code reading it.
  const source = stripComments(`${APP_JS}${LIB_JS}`);
  assert.deepEqual(missingNames(source, pinned), []);

  // `domain_key` was the one request body that handed the server a content
  // key. It is gone from the protocol; the dashboard must never grow it back.
  const superseded = ['bytes_freed', 'scrub.rate)', 'run.rate)', '{ key }', 'domain_key'];
  assert.deepEqual(presentNames(source, superseded), []);
});

// AGENTS.md, "Deployment-provider contract": the server knows no provider by
// name, and the dashboard holds itself to the same line. Needles are built by
// concatenation so this scan does not match its own source.
test('no file under dashboard/ names an ingress, edge, or access provider', () => {
  const needles = ['cloud' + 'flare', 'tail' + 'scale', 'ng' + 'rok', 'fast' + 'ly', 'akam' + 'ai'];
  const sources = {
    'index.html': HTML,
    'app.js': APP_JS,
    'lib.js': LIB_JS,
    'app.css': CSS,
    'dev/mock.mjs': MOCK,
    'test/html.test.mjs': read('test/html.test.mjs'),
    'test/lib.test.mjs': read('test/lib.test.mjs'),
    'test/app.test.mjs': read('test/app.test.mjs'),
    'test/dom.mjs': read('test/dom.mjs'),
  };
  assert.deepEqual(providerHits(sources, needles), []);
  // The page still shows the note; it keys on the mode not being the default.
  assert.ok(APP_JS.includes("mode !== 'none'"));
  assert.ok(MOCK.includes("process.env.OBSYNC_EDGE || 'none'"));
});

test('dev/mock.mjs sends the header set AGENTS.md pins', () => {
  // Comment-stripped, so the sentence explaining a header cannot stand in
  // for the code sending it, and so a comment naming a header the origin
  // must NOT send does not read as the origin sending it.
  const code = stripComments(MOCK);
  assert.deepEqual(
    missingNames(code, [
      "default-src 'self'; script-src 'self'; style-src 'self'",
      "object-src 'none'",
      "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
      "'X-Content-Type-Options': 'nosniff'",
      "'X-Frame-Options': 'DENY'",
      "'Referrer-Policy': 'no-referrer'",
      "'Cache-Control': 'no-store'",
      "'X-Obsync-Seq'",
      // The journal head is write activity, so it rides a response only
      // when the caller proved a credential, exactly as the origin does.
      "(credentialed ? { 'X-Obsync-Seq': String(seq) } : {})",
      // Page responses are isolated from other origins; the dashboard
      // opens no window and is embedded by nobody, so neither costs it
      // anything.
      "'Cross-Origin-Opener-Policy'] = 'same-origin'",
      "'Cross-Origin-Resource-Policy'] = 'same-origin'",
      // The CSP rides HTML responses only; the rest ride everything.
      "type.startsWith('text/html')",
      // Per response: Node ignores the server-wide property of this name.
      'res.sendDate = false',
      // Refuses a mutation whose double-submit header does not match.
      "req.headers['x-obsync-csrf']",
      'csrf_mismatch',
    ]),
    [],
  );
  // The origin owns neither the clock nor the transport policy, and no
  // request body it accepts names a key.
  assert.deepEqual(presentNames(code, ['Strict-Transport-Security', '_key']), []);
});

/* ---- the checks themselves ---------------------------------------------- */

test('the checks reject a hostile document', () => {
  assert.equal(missingDoctype('<meta charset="utf-8">').length, 1);
  assert.equal(missingDoctype('\n<!DOCTYPE html>').length, 1, 'not even a leading newline');
  assert.equal(missingDoctype('<!doctype html>\n<meta charset="utf-8">').length, 0);

  assert.equal(inlineScripts('<script>alert(1)</script>').length, 1);
  assert.equal(inlineScripts('<script type="module" src="/app.js"></script>').length, 0);

  assert.equal(styleAttributes('<div style="color:red">x</div>').length, 1);
  assert.equal(styleAttributes('<div class="x">no style here</div>').length, 0);

  assert.equal(eventAttributes('<button onclick="go()">x</button>').length, 1);
  assert.equal(eventAttributes('<button ONCLICK="go()">x</button>').length, 1);
  assert.equal(eventAttributes('<td data-label="Only">x</td>').length, 0);

  assert.equal(imagesWithoutAlt('<img src="/a.png">').length, 1);
  assert.equal(imagesWithoutAlt('<img src="/a.png" alt="a">').length, 0);

  assert.equal(controlsWithoutLabel('<input id="a"><label for="a">A</label>').length, 0);
  assert.equal(controlsWithoutLabel('<input id="a">').length, 1);
  assert.equal(controlsWithoutLabel('<input>').length, 1);
  assert.equal(controlsWithoutLabel('<select id="s"></select>').length, 1);

  assert.deepEqual(assetReferences('<link href="https://cdn.example/x.css">'), [
    'https://cdn.example/x.css',
  ]);

  assert.equal(forbiddenPatterns('node.innerHTML = x;', FORBIDDEN_JS).length, 1);
  assert.equal(forbiddenPatterns("el.style.width = '1px';", FORBIDDEN_JS).length, 1);
  assert.equal(forbiddenPatterns('fetch("https://evil.example")', FORBIDDEN_JS).length, 1);
  assert.equal(forbiddenPatterns('node.textContent = x;', FORBIDDEN_JS).length, 0);

  assert.equal(stripComments('a // b\nc'), 'a \nc');
  assert.equal(stripComments('a /* b\nc */ d'), 'a   d');
  assert.deepEqual(missingNames('has a', ['a', 'b']), ['b']);
  assert.deepEqual(presentNames('has a', ['a', 'b']), ['a']);
  // Built by concatenation for the same reason the needles are: this file is
  // one of the files the scan reads.
  const needle = 'cloud' + 'flare';
  assert.deepEqual(providerHits({ f: `runs on ${'Cloud' + 'Flare'}` }, [needle]), [`f: ${needle}`]);
  assert.deepEqual(providerHits({ f: 'runs on its own' }, [needle]), []);

  assert.deepEqual(mockRouteMarkers("get(`${ADMIN}/nope`)"), ["'GET /nope'"]);
  assert.deepEqual(mockRouteMarkers("function runJob(a) {\n}\nget(`${ADMIN}/x`)"), ["'GET /x'"]);
  assert.deepEqual(mockRouteMarkers("request('POST', `${ADMIN}/x/${id}/burn`)"), ['/burn$']);
  assert.deepEqual(missingMockRoutes("get(`${ADMIN}/nope`)", '// an empty mock'), ["'GET /nope'"]);
  assert.deepEqual(missingMockRoutes("get(`${ADMIN}/nope`)", "'GET /nope': () => ({})"), []);
});

test('the tag scanner survives quoted angle brackets and entities', () => {
  const scanned = tags('<p title="a > b">&lt;not a tag&gt;</p><br>');
  assert.deepEqual(scanned.map((t) => t.name), ['p', 'br']);
  assert.equal(attr(scanned[0].attrs, 'title'), 'a > b');
});

test('text reaches 4.5:1 and controls reach 3:1 in both schemes', () => {
  const css = read('app.css');
  const luminance = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => {
    const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
  };
  const dark = css.indexOf('prefers-color-scheme: dark');
  assert.ok(dark > 0);
  for (const scheme of [css.slice(0, dark), css.slice(dark)]) {
    const token = (name) => scheme.match(new RegExp(`--${name}: (#[0-9a-f]{6});`))[1];
    assert.ok(ratio(token('warn'), token('warn-bg')) >= 4.5, '--warn on --warn-bg');
    for (const ground of ['bg', 'surface']) {
      for (const ink of ['ink', 'ink-2', 'accent', 'danger', 'ok', 'warn']) {
        assert.ok(ratio(token(ink), token(ground)) >= 4.5, `--${ink} on --${ground}`);
      }
      assert.ok(ratio(token('control'), token(ground)) >= 3, `--control on --${ground}`);
    }
  }
  for (const rule of [/^button \{[^}]*\}/m, /^input \{[^}]*\}/m]) {
    assert.match(css.match(rule)[0], /border: 1px solid var\(--control\)/);
  }
  const controls = [...css.matchAll(/^\s*((?:button|input)[^{,]*(?:,[^{]*)?)\{([^}]*)\}/gm)];
  assert.ok(controls.length >= 2);
  for (const [, selector, body] of controls) {
    assert.doesNotMatch(body, /border[^;]*var\(--rule\)/, `${selector.trim()} draws its border in --rule`);
  }
});
