/* The four pages. Every number is worked out here from window.SBUX (built by build_dashboards.py from the dataset). */
(function () {
  'use strict';
  const { h, esc, fmt, ts, panel, strip, scatter, bars, segments, table, marker } = Kit;
  const S = window.SBUX;

  /* ---------- data ---------- */
  const FAM = {
    'Text only': { color: 'var(--textonly)', short: 'Text only' },
    'Pickup-time video': { color: 'var(--pickup)', short: 'Pickup-time video' },
    'Rewards video': { color: 'var(--rewards)', short: 'Rewards video' },
    "Peer ad (Dunkin')": { color: 'var(--peer)', short: 'Dunkin’ (peer)' },
  };
  const FAM_ORDER = ['Text only', 'Pickup-time video', 'Rewards video'];
  const SHAPE = { Seattle: 'circle', Boston: 'diamond', Vancouver: 'square', Providence: 'triangle' };
  const num = (id) => parseInt(id.split('_')[1], 10);
  const ADS = Object.fromEntries(S.ads.map((a) => [a.ad_id, a]));
  const OWN_ADS = S.ads.filter((a) => a.ad_source === 'campaign')
    .sort((a, b) => FAM_ORDER.indexOf(a.family) - FAM_ORDER.indexOf(b.family) || num(a.ad_id) - num(b.ad_id)).map((a) => a.ad_id);
  const PEER_ADS = S.ads.filter((a) => a.ad_source === 'peer').map((a) => a.ad_id);
  const OWN = S.deliveries.filter((d) => !d.peer);
  const PEER = S.deliveries.filter((d) => d.peer);
  const UNIQUE = OWN.filter((d) => d.unique);
  const SCOPE = Object.fromEntries(S.scopes.map((x) => [x.scope_id, x]));
  const DELIVERY = Object.fromEntries(S.deliveries.map((d) => [d.delivery_id, d]));
  const REQ = Object.fromEntries(S.requests.map((r) => [r.case_id, r]));
  const CITIES = ['Seattle', 'Boston', 'Vancouver'];
  const LIMIT = 10; // the uninstall limit in 17 of the 19 requests (case_04 uses 14)

  function pool(rs) {
    const sum = (k) => rs.reduce((a, r) => a + (r[k] || 0), 0);
    const spend = sum('spend_usd'), imp = sum('impressions'), clk = sum('clicks'), inst = sum('installs'), ord = sum('first_orders'), un = sum('uninstalled'), ub = sum('uninstall_base');
    return { n: rs.length, spend, imp, clk, inst, ord, un, ub, ctr: imp ? 100 * clk / imp : null, c2i: clk ? 100 * inst / clk : null,
      i2o: inst ? 100 * ord / inst : null, cpo: ord ? spend / ord : null, unr: ub ? 100 * un / ub : null };
  }
  const uniq = (a) => [...new Set(a)];
  const byDate = (a, b) => a.delivery_date.localeCompare(b.delivery_date);
  const range = (vals, f) => (vals.length ? `${f(Math.min(...vals))} to ${f(Math.max(...vals))}` : '–');

  /* ---------- shared pieces ---------- */
  function chrome(page) {
    const links = [['index.html', 'Overview', 'index'], ['ads.html', 'Ads', 'ads'], ['performance.html', 'Performance', 'performance'], ['questions.html', 'Questions & agent', 'questions']];
    const root = document.documentElement;
    const stored = localStorage.getItem('sbux-theme');
    if (stored) root.dataset.theme = stored;
    const dark = () => (root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches);
    const btn = h('button', { type: 'button', class: 'chip theme', 'aria-label': 'Switch between light and dark' }, dark() ? 'Light mode' : 'Dark mode');
    btn.addEventListener('click', () => {
      root.dataset.theme = dark() ? 'light' : 'dark';
      localStorage.setItem('sbux-theme', root.dataset.theme);
      btn.textContent = dark() ? 'Light mode' : 'Dark mode';
    });
    document.body.prepend(h('header', { class: 'top' }, h('div', { class: 'wrap' },
      h('a', { class: 'brand', href: 'index.html' }, 'Starbucks ', h('span', {}, 'data dashboards')),
      h('nav', { 'aria-label': 'Pages' }, links.map(([href, label, key]) => h('a', { href, 'aria-current': key === page ? 'page' : null }, label))), btn)));
    document.querySelector('main').append(h('footer', { class: 'foot' },
      'Built from the project dataset (campaign_03 only) by ', h('span', { class: 'code' }, 'build_dashboards.py'),
      '. The dataset was only read, never changed. The extracted rows are in the ', h('span', { class: 'code' }, 'data'), ' folder next to these pages.'));
  }
  const head = (client, title, lede) => h('div', { class: 'head' }, h('h1', {}, client ? [h('span', { class: 'client' }, client), h('br'), title] : title), h('p', { class: 'lede' }, lede));
  const block = (title, intro, ...kids) => h('section', { class: 'block' }, h('h2', {}, title), intro ? h('p', { class: 'intro' }, intro) : null, ...kids);
  const famDot = (f) => h('span', { class: 'fam' }, h('i', { style: 'background:' + FAM[f].color }), FAM[f].short);
  const chip = (label, pressed, on, color) => {
    const b = h('button', { type: 'button', class: 'chip', 'aria-pressed': String(pressed) }, color ? h('span', { class: 'dot', style: 'background:' + color }) : null, label);
    b.addEventListener('click', on);
    return b;
  };
  function legend(o = {}) {
    const parts = [];
    if (o.fam !== false) FAM_ORDER.forEach((k) => parts.push(h('span', {}, h('i', { class: 'sw', style: 'background:' + FAM[k].color }), k)));
    if (o.city !== false) parts.push(h('span', {}, h('i', { class: 'sw', style: 'background:var(--ink2)' }), 'Seattle'), h('span', {}, h('i', { class: 'dm', style: 'background:var(--ink2)' }), 'Boston'), h('span', {}, h('i', { class: 'sq', style: 'background:var(--ink2)' }), 'Vancouver'));
    if (o.hollow !== false) parts.push(h('span', {}, h('i', { class: 'hl' }), 'Hollow = request marks it not eligible'));
    return h('div', { class: 'legend' }, parts);
  }
  const recTip = (r) => `<b>${esc(r.ad_id)}</b> <span class="m">${esc(FAM[r.family].short)}</span><br>${esc(r.region)} · ${esc(r.platform)} · ${fmt.date(r.delivery_date)}<br>`
    + `<span class="m">${esc(r.audience)}</span><br>Spent ${fmt.usd2(r.spend_usd)} → ${fmt.int(r.first_orders)} first orders = <b>${fmt.usd2(r.cost_per_first_order)}</b> each<br>`
    + `Uninstalled ${fmt.int(r.uninstalled)} of ${fmt.int(r.uninstall_base)} new installs (${fmt.pct(r.uninstall_rate_pct)})`
    + (r.eligible === 0 ? `<br><span class="m">Marked not eligible in request ${esc(r.case_id)}</span>` : `<br><span class="m">Request ${esc(r.case_id)}</span>`)
    + (r.revised ? '<br><span class="m">The first report of this result was later revised</span>' : '');
  const recColumns = [
    { label: 'Request', key: 'case_id' }, { label: 'City', key: 'region' }, { label: 'App', key: 'platform' },
    { label: 'Audience', key: 'audience' }, { label: 'Date', get: (r) => fmt.date(r.delivery_date) },
    { label: 'Eligible', get: (r) => (r.eligible === 1 ? 'yes' : r.eligible === 0 ? 'no' : '–') },
    { label: 'Spend', align: 'r', get: (r) => fmt.usd2(r.spend_usd) }, { label: 'Clicks', align: 'r', get: (r) => fmt.int(r.clicks) },
    { label: 'Installs', align: 'r', get: (r) => fmt.int(r.installs) }, { label: 'First orders', align: 'r', get: (r) => fmt.int(r.first_orders) },
    { label: 'Cost per first order', align: 'r', get: (r) => fmt.usd2(r.cost_per_first_order) },
    { label: 'Uninstall rate', align: 'r', get: (r) => fmt.pct(r.uninstall_rate_pct) },
  ];
  const tag = (kind, icon, text) => h('span', { class: 'tag ' + kind }, h('span', { class: 'ic', 'aria-hidden': 'true' }, icon), text);

  /* a tiny markdown reader, enough for the campaign brief */
  const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`(.+?)`/g, '<span class="code">$1</span>');
  function brief(md) {
    const root = h('div', { class: 'brief' });
    let ul = null;
    md.split(/\r?\n/).forEach((line) => {
      if (/^#\s/.test(line)) { root.append(h('h1', { html: inline(line.replace(/^#\s*/, '')) })); ul = null; }
      else if (/^##\s/.test(line)) { root.append(h('h2', { html: inline(line.replace(/^##\s*/, '')) })); ul = null; }
      else if (/^-\s/.test(line)) { if (!ul) { ul = h('ul'); root.append(ul); } ul.append(h('li', { html: inline(line.replace(/^-\s*/, '')) })); }
      else if (line.trim()) { root.append(h('p', { html: inline(line) })); ul = null; }
    });
    return root;
  }

  /* head-to-head test cards */
  const TEST_NOTES = {
    'ab-test_01': 'Both groups were drawn at random from the same new-customer audience and got the same $72. The design is fair, but there are only 20 first orders in total, so the gap is a hint, not proof.',
    'ab-test_412': 'An independent post-flight check found every person in exactly one group, with no overlap. This is the clean version of the comparison.',
    'ab-test_219': 'The audience was topped up mid-test from the general Seattle pool, so the groups are not comparable. It shows the same spend and orders as ab-test_412, yet it cannot support a claim.',
    'ab-test_249': 'Randomised before delivery and signed off by the account owner. But the traffic handoff also lists a button difference (Learn More vs Install Now), so the gap may not come from the presentation alone.',
    'ab-test_394': 'Same pair of ads as ab-test_249 with the arms swapped. Randomised before delivery; the button also differs, so read it with the same care.',
  };
  function testCard(id) {
    const rows = S.ab_tests.filter((t) => t.comparison_id === id), arms = {};
    rows.forEach((t) => (arms[t.arm_id] = arms[t.arm_id] || []).push(t));
    const blocks = Object.entries(arms).map(([arm, list]) => {
      const recs = list.map((t) => DELIVERY[t.delivery_id]);
      return { arm, recs, p: pool(recs), ad: ADS[recs[0].ad_id], list };
    });
    const [a, b] = blocks.map((x) => x.ad), diffs = [];
    if (a && b) {
      if (a.family !== b.family) diffs.push(`Format: ${a.family} vs ${b.family}`);
      if (a.cta !== b.cta) diffs.push(`Button: “${a.cta}” vs “${b.cta}”`);
      if (a.ad_copy !== b.ad_copy) diffs.push('Words differ: ' + (b.ad_copy.includes(a.ad_copy.split('\n').pop()) ? 'the second ad adds a line before the original' : 'different caption'));
    }
    const best = blocks.reduce((m, x) => (x.p.cpo !== null && (m === null || x.p.cpo < m.p.cpo) ? x : m), null);
    return h('article', { class: 'test', id: 'test-' + id },
      h('h3', {}, id, h('span', { class: 'muted' }, ' · ', blocks.map((x) => x.ad.ad_id).join(' vs '), ' · ', blocks[0].recs[0].region, ', ', fmt.date(blocks[0].recs[0].delivery_date))),
      diffs.length ? h('p', { class: 'muted', style: 'margin-top:2px' }, 'What differs: ', diffs.join('; ')) : null,
      h('div', { class: 'arms' }, blocks.map((x) => h('div', { class: 'arm', style: '--c:' + FAM[x.ad.family].color },
        h('div', { class: 'small' }, `${x.arm.replace('_', ' ')} · ${x.ad.ad_id}`),
        h('b', {}, fmt.usd2(x.p.cpo)), h('span', { class: 'small' }, ' per first order', x === best ? ' (lower)' : ''),
        h('div', { class: 'small' }, `${fmt.usd2(x.p.spend)} spent → ${fmt.int(x.p.ord)} first orders`),
        x.recs.length > 1 ? h('div', { class: 'small' }, x.recs.map((r) => `${fmt.usd2(r.spend_usd)} → ${fmt.int(r.first_orders)} (${fmt.usd2(r.cost_per_first_order)})`).join(' + ')) : null))),
      h('p', { class: 'why' }, h('b', { style: 'color:var(--ink)' }, 'What to notice: '), TEST_NOTES[id] || ''),
      h('details', {}, h('summary', {}, 'How the groups were assigned (from the dataset)'), h('p', {}, blocks[0].list[0].assignment_method || '–'),
        h('p', {}, h('b', {}, 'Held fixed: '), blocks[0].list[0].held_fixed || '–')));
  }

  /* ---------- OVERVIEW ---------- */
  function overview(main) {
    const P = pool(UNIQUE), [client, title] = S.brief_title.split(' · ');
    main.append(head(client, title, 'Everything the project dataset holds about this one campaign, and how our agent turns it into a budget plan. Each chart names the file its numbers come from.'));
    const steps = [
      { big: fmt.compact(P.imp), what: 'Ad shown', how: 'Facebook and Instagram feeds, iPhone users', rate: '' },
      { big: fmt.compact(P.clk), what: 'Click', how: 'A person taps the ad', rate: fmt.pct(P.ctr) + ' of views' },
      { big: fmt.compact(P.inst), what: 'First install', how: 'Installs the app for the first time within 24 hours of the click', rate: fmt.pct(P.c2i) + ' of clicks' },
      { big: fmt.compact(P.ord), what: 'First paid order', how: 'Pays for a first in-app order, fulfilled at a participating store, within 48 hours of the install', rate: fmt.pct(P.i2o) + ' of installs' },
    ];
    main.append(h('div', { class: 'journey', role: 'list' }, steps.map((x) => h('div', { class: 'step', role: 'listitem' },
      h('div', { class: 'rate' }, x.rate), h('div', { class: 'big num' }, x.big), h('div', { class: 'what' }, x.what), h('div', { class: 'how' }, x.how)))));
    const dates = UNIQUE.map((d) => d.delivery_date).sort();
    main.append(h('div', { class: 'facts' },
      h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.usd(P.spend)), h('span', {}, 'spent across the records')),
      h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.usd2(P.cpo)), h('span', {}, 'per first order (the campaign’s main measure)')),
      h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.pct(P.unr)), h('span', {}, 'of new installs uninstalled within 7 days')),
      h('div', { class: 'fact' }, h('b', { class: 'num' }, `${P.n} of ${OWN.length}`), h('span', {}, 'unique delivery records')),
      h('div', { class: 'fact' }, h('b', { class: 'num' }, `${fmt.day(dates[0])} – ${fmt.date(dates[dates.length - 1])}`), h('span', {}, 'when they ran'))));
    const budget = (S.brief.match(/Total budget\*\*\s*USD\s*([\d,]+)/) || [])[1];
    main.append(h('p', { class: 'note' }, `The totals add up every unique delivery record from all ${S.requests.length} requests. Each request carries its own slice of evidence and many overlap, so read them as the shape of the data, not as one campaign’s lifetime results${budget ? ` (the brief’s own budget is $${budget})` : ''}.`));

    /* the brief */
    const at = (re) => (S.brief.match(re) || [])[1];
    main.append(block('What the client asked for', 'The brief is the first thing the agent reads. It sets what counts as a success and how much money there is.',
      h('div', { class: 'grid cols2' },
        h('section', { class: 'panel' }, h('header', {}, h('h3', {}, 'The brief, as written')), h('div', { style: 'margin-top:8px' }, brief(S.brief)),
          h('p', { class: 'src' }, 'Source: ', h('code', {}, 'dataset/campaign_briefs/starbucks.md'))),
        h('section', { class: 'panel' }, h('header', {}, h('h3', {}, 'In plain words')),
          h('dl', { class: 'kv', style: 'margin-top:12px' },
            h('dt', {}, 'Goal'), h('dd', {}, 'Adults with iPhones in Seattle and Boston install the app and place a first order.'),
            h('dt', {}, 'Success'), h('dd', {}, 'A new customer clicks, installs within 24 hours, and pays for a first order within 48 hours. Each customer counts once; cancelled, refunded and repeat orders do not.'),
            h('dt', {}, 'Main measure'), h('dd', {}, 'Cost per first fulfilled order. Lower is better.'),
            h('dt', {}, 'Money'), h('dd', {}, `$${at(/Total budget\*\*\s*USD\s*([\d,]+)/) || '–'} in total, of which up to $${at(/Testing allowance\*\*\s*Up to USD\s*([\d,]+)/) || '–'} may go on tests.`),
            h('dt', {}, 'Limit'), h('dd', {}, `Most requests also set a limit: no more than ${LIMIT}% of new installs may uninstall within 7 days.`),
            h('dt', {}, 'Deadline'), h('dd', {}, at(/Decision deadline\*\*\s*(.+)/) || '–'))))));

    /* how the data connects */
    const c = (a) => S.ads.filter((x) => x.family === a && x.ad_source === 'campaign').length;
    const levels = [
      { n: '1', unit: 'campaign', t: S.campaign_id, p: 'The brief: goal, how success is counted, budget and deadline.', files: ['campaign_briefs/starbucks.md'] },
      { n: String(OWN_ADS.length), unit: `ads (+${PEER_ADS.length} peer)`, t: 'Ads',
        p: 'Each ad is a creative version: the words, a button, and sometimes a video. One Dunkin’ ad is kept only as a comparison.',
        li: [`Text only: ${c('Text only')}`, `Pickup-time video: ${c('Pickup-time video')}`, `Rewards video: ${c('Rewards video')}`], files: ['ads.sqlite', 'media/starbucks/*.mp4'] },
      { n: String(S.requests.length), unit: 'requests', t: 'Questions from the client team',
        p: `Each has its own budget, cutoff date, deadline, objective and uninstall limit. ${S.requests.filter((r) => r.split === 'sample').length} come with sample answers; ${S.requests.filter((r) => r.split === 'scored').length} are scored.`,
        files: ['marketing_requests.csv', 'sample_marketing_requests.csv'] },
      { n: String(S.scopes.length), unit: 'placements', t: 'Where money can go',
        p: 'Per request: city × app feed × audience, whether the request allows it (eligible), and sometimes a spend cap. Cities: Seattle, Boston and Vancouver.', files: ['case_scopes.sqlite'] },
      { n: String(OWN.length), unit: 'delivery records', t: 'What actually ran',
        p: `One row per ad in a placement for a day or block: views, clicks, spend. ${UNIQUE.length} are unique once exact repeats across requests are removed.`, files: ['delivery_report.sqlite'] },
      { n: String(S.outcomes.filter((o) => !DELIVERY[o.delivery_id].peer).length), unit: 'reports on those records', t: 'What happened afterwards',
        p: 'Reports arrive on later dates. A request may only use the ones dated on or before its cutoff.',
        li: [`${S.outcomes.filter((o) => !DELIVERY[o.delivery_id].peer).length} result reports (installs, first orders; ${OWN.filter((d) => d.revised).length} results were later revised)`,
          `${S.uninstalls.filter((o) => !DELIVERY[o.delivery_id].peer).length} uninstall reports`, `${S.segments.filter((o) => !DELIVERY[o.delivery_id].peer).length} video viewer rows`,
          `${S.ab_tests.length} test rows in ${uniq(S.ab_tests.map((t) => t.comparison_id)).length} comparisons`, `${S.limits.length} booking limits`],
        files: ['outcome_reports.sqlite', 'secondary_reports.sqlite', 'video_segment_metrics.sqlite', 'ab_tests.sqlite', 'ad_limits.sqlite'] },
    ];
    main.append(block('How the data connects', 'Read from the top down: one campaign has ads, the client asks questions about them, each question lists places to spend, and each place has delivery records with reports behind them.',
      h('div', { class: 'flow' }, levels.map((l) => h('div', { class: 'lvl' },
        h('div', { class: 'n num' }, l.n, h('small', {}, l.unit)),
        h('div', {}, h('h3', {}, l.t), h('p', {}, l.p), l.li ? h('ul', {}, l.li.map((x) => h('li', {}, x))) : null,
          h('p', { class: 'fine', style: 'margin-top:8px' }, 'Files: ', l.files.map((f, i) => [i ? ', ' : '', h('span', { class: 'code' }, f)]))))))));

    /* where each number comes from */
    const rowsUse = [
      ['campaign_briefs/starbucks.md', '1 file', 'Goal, success rule, budget, deadline', 'The first 1,500 characters go to the model as background. The goal and the two windows define what counts as a first order.'],
      ['ads.sqlite + media/', `${S.ads.length} ads`, 'Words, button, video file', 'Ad words go to the model. For creative checks the agent looks at frames of the video, and may only claim what it saw.'],
      ['marketing_requests.csv', `${S.requests.length} questions`, 'Question, budget, cutoff, deadline, objective, uninstall limit', 'The question and its settings drive everything. The cutoff (as_of) hides every record dated after it.'],
      ['case_scopes.sqlite', `${S.scopes.length} placements`, 'City, app feed, audience, eligible, spend cap', 'Decides which placements may be funded and how much each may take.'],
      ['delivery_report.sqlite', `${OWN.length} records`, 'Views, clicks, spend', 'The spend side of cost per first order. Code does the arithmetic, the model never does.'],
      ['outcome_reports.sqlite', `${S.outcomes.filter((o) => !DELIVERY[o.delivery_id].peer).length} reports`, 'Installs and first orders, as running totals; some revised later', 'The order count behind cost per first order. The latest report dated on or before the cutoff is used; a conflict between reports is flagged.'],
      ['secondary_reports.sqlite', `${S.uninstalls.filter((o) => !DELIVERY[o.delivery_id].peer).length} reports`, 'Uninstalls within 7 days of new installs', `Tested against the request’s limit (usually ${LIMIT}%). Over the limit means the placement fails, however cheap.`],
      ['video_segment_metrics.sqlite', `${S.segments.filter((o) => !DELIVERY[o.delivery_id].peer).length} rows`, 'Viewers at the start and end of video segments, button clicks', 'Evidence for creative suggestions, such as which opening segment earns clicks. Timestamps are taken from these rows, never invented.'],
      ['ab_tests.sqlite', `${S.ab_tests.length} rows`, 'The arms of each comparison and how people were assigned', 'Decides what a comparison may claim. Unfair assignment means the agent must not credit the change.'],
      ['ad_limits.sqlite', `${S.limits.length} limits`, 'How much more may be booked on an ad in a placement, with notes', 'A hard ceiling on the amount. Later notes replace earlier ones; notes dated after the cutoff are only cited, not used.'],
    ];
    main.append(block('Where each number comes from, and how the agent uses it', 'The agent does not browse or remember anything else. These ten sources are all it works from.',
      h('div', { class: 'panel', style: 'margin-top:16px' }, h('div', { class: 'tbl-wrap', style: 'margin-top:0' }, table(
        [{ label: 'Dataset file', get: (r) => h('span', { class: 'code' }, r[0]) }, { label: 'Starbucks rows', key: '1' }, { label: 'What it holds', key: '2' }, { label: 'How the agent uses it', key: '3' }], rowsUse)))));

    /* when */
    const months = {};
    OWN.forEach((d) => { const k = d.delivery_date.slice(0, 7); months[k] = (months[k] || 0) + 1; });
    const mrows = Object.keys(months).sort().map((k) => ({ label: new Date(k + '-01T00:00:00Z').toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' }), value: months[k], color: 'var(--ink2)', tip: `${months[k]} delivery records` }));
    main.append(block('When the data is from', null, h('div', { class: 'grid' }, panel({
      title: `Most delivery records are from May 2026, just before the requests’ cutoffs (${fmt.date(S.requests.map((r) => r.as_of).sort()[0])} to ${fmt.date(S.requests.map((r) => r.as_of).sort().pop())})`,
      sub: 'Number of delivery records per month.', chart: (host) => bars(host, { rows: mrows, valueFormat: fmt.int, band: 28, aria: 'Delivery records per month' }),
      table: { columns: [{ label: 'Month', key: 'label' }, { label: 'Records', align: 'r', key: 'value' }], rows: mrows }, source: ['data/delivery_records.csv'] }))));
  }

  /* ---------- ADS ---------- */
  function ads(main) {
    main.append(head('Starbucks', 'The ads', `${OWN_ADS.length} Starbucks ads in three creative families, plus one Dunkin’ ad the agent only sees as context. Pick an ad to see what it says, where it ran and how it did.`));
    const state = { ad: OWN_ADS.includes(location.hash.slice(1)) || PEER_ADS.includes(location.hash.slice(1)) ? location.hash.slice(1) : OWN_ADS[0] };

    /* strip */
    const per = OWN_ADS.map((id) => ({ id, p: pool(UNIQUE.filter((d) => d.ad_id === id)) }));
    const sorted = per.filter((x) => x.p.cpo !== null).sort((a, b) => a.p.cpo - b.p.cpo), lo = sorted[0], hi = sorted[sorted.length - 1];
    const cats = OWN_ADS.map((id) => ({ key: id, label: id, sub: `${FAM[ADS[id].family].short} · ${UNIQUE.filter((d) => d.ad_id === id).length} records`, color: FAM[ADS[id].family].color }));
    main.append(block('How the ads compare', null, h('div', { class: 'grid' }, panel({
      title: `Cost per first order runs from ${fmt.usd2(lo.p.cpo)} (${lo.id}) to ${fmt.usd2(hi.p.cpo)} (${hi.id}), but the highest ads have only ${UNIQUE.filter((d) => d.ad_id === hi.id).length} records`,
      sub: 'Each mark is one delivery record. Lower is better. Marks that sit far apart for one ad mean its result depends heavily on the placement.',
      legend: legend(),
      chart: (host) => strip(host, { cats, items: UNIQUE, cat: (r) => r.ad_id, x: (r) => r.cost_per_first_order, color: (r) => FAM[r.family].color, shape: (r) => SHAPE[r.region], hollow: (r) => r.eligible === 0,
        tip: recTip, xFormat: (v) => '$' + v, xLabel: 'Cost per first order (USD)', aria: 'Cost per first order for every delivery record, by ad' }),
      table: { columns: [{ label: 'Ad', key: 'id' }, { label: 'Family', get: (r) => ADS[r.id].family }, { label: 'Records', align: 'r', get: (r) => r.p.n }, { label: 'Spend', align: 'r', get: (r) => fmt.usd(r.p.spend) },
        { label: 'First orders', align: 'r', get: (r) => fmt.int(r.p.ord) }, { label: 'Cost per first order', align: 'r', get: (r) => fmt.usd2(r.p.cpo) }, { label: 'Uninstall rate', align: 'r', get: (r) => fmt.pct(r.p.unr) }], rows: per },
      source: ['data/delivery_records.csv'] }))));

    /* cards */
    const cardsHost = h('div', { class: 'ads' }), detail = h('section', { class: 'detail', id: 'detail', 'aria-live': 'polite' });
    const cardOf = (id) => {
      const a = ADS[id], f = FAM[a.family], rs = (a.ad_source === 'peer' ? PEER : UNIQUE).filter((d) => d.ad_id === id), p = pool(rs);
      const b = h('button', { type: 'button', class: 'ad' + (a.ad_source === 'peer' ? ' peer' : ''), style: '--c:' + f.color, 'aria-pressed': String(state.ad === id), 'data-ad': id },
        h('div', { class: 'id' }, id, h('span', { class: 'kind' }, a.ad_source === 'peer' ? 'comparison only' : f.short)),
        h('div', { class: 'copy' }, a.ad_copy),
        a.ad_source === 'peer' ? h('div', { class: 'mini' }, h('div', {}, h('b', {}, rs.length), 'records'), h('div', {}, h('b', {}, fmt.usd(p.spend)), 'spent'))
          : h('div', { class: 'mini' }, h('div', {}, h('b', {}, fmt.usd2(p.cpo)), 'per first order'), h('div', {}, h('b', {}, fmt.pct(p.unr)), 'uninstalled'),
            h('div', {}, h('b', {}, p.n), 'records'), h('div', {}, h('b', {}, uniq(rs.map((r) => r.region)).join(', ')), 'cities')));
      b.addEventListener('click', () => { state.ad = id; history.replaceState(null, '', '#' + id); markCards(); showDetail(true); });
      return b;
    };
    const markCards = () => cardsHost.querySelectorAll('.ad').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.ad === state.ad)));
    [...OWN_ADS, ...PEER_ADS].forEach((id) => cardsHost.append(cardOf(id)));
    main.append(block('Each ad', 'Colour shows the creative family everywhere on these pages: blue is the pickup-time video, orange the rewards video, aqua the text-only ad.', cardsHost, detail));

    function showDetail(scroll) {
      const id = state.ad, a = ADS[id], f = FAM[a.family], peer = a.ad_source === 'peer';
      const recs = (peer ? PEER : OWN).filter((d) => d.ad_id === id).sort(byDate), uniqRecs = recs.filter((d) => d.unique || peer), p = pool(uniqRecs);
      const cities = uniq(recs.map((d) => d.region)), cases = uniq(recs.map((d) => d.case_id).filter(Boolean));
      const media = a.media_file;
      const creative = media && media.endsWith('.mp4') ? h('div', { class: 'creative' }, h('video', { src: 'media/' + media, controls: true, preload: 'metadata', playsinline: true, 'aria-label': `The video of ${id}` }))
        : media ? h('div', { class: 'creative' }, h('img', { src: 'media/' + media, alt: `The picture of ${id}` }))
          : h('div', { class: 'creative textonly' }, h('div', {}, h('div', { class: 'bubble' }, a.ad_copy.split('\n').map((t, i) => [i ? h('br') : null, t])), h('span', { class: 'btn' }, a.cta || '')));
      const dur = h('span');
      const vid = creative.querySelector('video');
      if (vid) vid.addEventListener('loadedmetadata', () => { dur.textContent = ` · ${vid.duration.toFixed(0)} seconds long`; });
      const lims = S.limits.filter((l) => l.ad_id === id), latest = {};
      lims.forEach((l) => { const k = l.scope_id; if (!latest[k] || l.reported_on >= latest[k].reported_on) latest[k] = l; });
      const latestVals = Object.values(latest).map((l) => l.max_spend_usd);
      const tests = uniq(S.ab_tests.filter((t) => recs.some((r) => r.delivery_id === t.delivery_id)).map((t) => t.comparison_id));
      const cpoVals = uniqRecs.map((r) => r.cost_per_first_order).filter((v) => v !== null), unVals = uniqRecs.map((r) => r.uninstall_rate_pct).filter((v) => v !== null);
      detail.replaceChildren(
        h('h2', { style: 'font-size:21px;letter-spacing:-.015em' }, id, ' ', h('span', { class: 'muted', style: 'font-weight:450' }, peer ? 'Dunkin’ ad, for comparison only' : f.short)),
        h('div', { class: 'top-row', style: 'margin-top:16px' }, h('div', {}, creative, h('p', { class: 'fine', style: 'margin-top:6px' }, media ? (media.endsWith('.mp4') ? 'Video file' : 'Picture') : 'Text only: no picture or video', dur)),
          h('dl', { class: 'kv' },
            h('dt', {}, 'Words'), h('dd', {}, a.ad_copy.split('\n').map((t, i) => [i ? h('br') : null, t])),
            h('dt', {}, 'Button'), h('dd', {}, a.cta || 'none'),
            h('dt', {}, 'Shown to'), h('dd', {}, peer ? `${cities.join(', ')} (peer data)` : `iPhone users in ${cities.join(', ')}; ${uniq(recs.map((d) => d.platform)).join(' and ')}`),
            h('dt', {}, 'When'), h('dd', {}, recs.length ? `${fmt.date(recs[0].delivery_date)} to ${fmt.date(recs[recs.length - 1].delivery_date)}` : '–'),
            h('dt', {}, 'Records'), h('dd', {}, `${recs.length} delivery records` + (peer ? '' : ` from ${cases.length} requests (${uniqRecs.length} unique)`)),
            peer ? null : [h('dt', {}, 'Results'), h('dd', {}, `Cost per first order ${range(cpoVals, fmt.usd2)}; uninstall rate ${range(unVals, (v) => fmt.pct(v, 0))}`)],
            peer ? null : [h('dt', {}, 'Head-to-head tests'), h('dd', {}, tests.length ? tests.map((t, i) => [i ? ', ' : '', h('a', { href: '#test-' + t }, t)]) : 'none recorded')],
            peer ? null : [h('dt', {}, 'Extra spend allowed'), h('dd', {}, latestVals.length ? `${range(latestVals, fmt.usd)} in the latest notes (${lims.length} notes across ${uniq(lims.map((l) => l.case_id)).length} requests)` : 'no ad-specific limit recorded')])));
      if (peer) {
        detail.append(h('div', { class: 'grid' }, panel({ title: 'The four Dunkin’ records the agent can see as context', sub: 'The agent never funds this ad. It is shown only so a question can be answered against a competitor.',
          chart: (host) => host.append(table(recColumns.filter((c) => !['Request', 'Eligible', 'Installs', 'Uninstall rate'].includes(c.label)), recs)),
          source: ['data/delivery_records.csv (peer = 1)'] })));
      } else {
        const cityRows = CITIES.filter((c) => recs.some((d) => d.region === c)).map((c) => ({ city: c, ...pool(uniqRecs.filter((d) => d.region === c)) }));
        const grid = h('div', { class: 'grid' });
        grid.append(panel({
          title: `By city: ${cityRows.map((r) => `${r.city} ${fmt.usd2(r.cpo)}`).join(' vs ')} per first order`, sub: 'All unique records of this ad, pooled per city.',
          chart: (host) => host.append(table([{ label: 'City', key: 'city' }, { label: 'Records', align: 'r', key: 'n' }, { label: 'Spend', align: 'r', get: (r) => fmt.usd(r.spend) }, { label: 'Clicks', align: 'r', get: (r) => fmt.int(r.clk) },
            { label: 'Installs', align: 'r', get: (r) => fmt.int(r.inst) }, { label: 'First orders', align: 'r', get: (r) => fmt.int(r.ord) }, { label: 'Cost per first order', align: 'r', get: (r) => fmt.usd2(r.cpo) }, { label: 'Uninstall rate', align: 'r', get: (r) => fmt.pct(r.unr) }], cityRows)),
          source: ['data/delivery_records.csv'] }));
        const segs = S.segments.filter((x) => recs.some((r) => r.delivery_id === x.delivery_id));
        if (segs.length) {
          const items = segs.map((x) => { const r = DELIVERY[x.delivery_id]; return { start: x.segment_start_ms, end: x.segment_end_ms, kept: 100 * x.playbacks_at_end / x.playbacks_at_start, color: f.color,
            tip: `<b>${fmt.secs(x.segment_start_ms)} to ${fmt.secs(x.segment_end_ms)}</b><br>${fmt.int(x.playbacks_at_start)} viewers at the start, ${fmt.int(x.playbacks_at_end)} at the end (${(100 * x.playbacks_at_end / x.playbacks_at_start).toFixed(0)}% stayed)<br>${x.cta_clicks} button clicks (${(100 * x.cta_clicks / x.playbacks_at_start).toFixed(1)} per 100 viewers)<br><span class="m">${esc(r.region)} · ${fmt.date(r.delivery_date)} · ${esc(r.case_id)}</span>` }; });
          const first = items.filter((i) => i.start === 0).map((i) => i.kept);
          grid.append(panel({
            title: first.length ? `In the opening segment, ${Math.min(...first).toFixed(0)}% to ${Math.max(...first).toFixed(0)}% of viewers stay to the end of it` : 'How many viewers stay through each part of the video',
            sub: 'Each line is one segment of one record: it runs from the segment’s first to last second, at the share of viewers who were still watching at its end.',
            chart: (host) => segments(host, { items, aria: `Share of viewers who stay through each segment of ${id}` }),
            table: { columns: [{ label: 'Request', get: (r) => DELIVERY[r.delivery_id].case_id }, { label: 'City', get: (r) => DELIVERY[r.delivery_id].region }, { label: 'Segment', get: (r) => `${fmt.secs(r.segment_start_ms)} to ${fmt.secs(r.segment_end_ms)}` },
              { label: 'Viewers at start', align: 'r', get: (r) => fmt.int(r.playbacks_at_start) }, { label: 'At end', align: 'r', get: (r) => fmt.int(r.playbacks_at_end) }, { label: 'Button clicks', align: 'r', key: 'cta_clicks' }], rows: segs },
            source: ['data/video_segments.csv'] }));
        }
        grid.append(h('section', { class: 'panel' }, h('details', {}, h('summary', { style: 'cursor:pointer;font-weight:650' }, `All ${recs.length} delivery records of ${id}`),
          h('div', { class: 'tbl-wrap' }, table(recColumns, recs))), h('p', { class: 'src' }, 'Source: ', h('code', {}, 'data/delivery_records.csv'))));
        if (lims.length) {
          grid.append(h('section', { class: 'panel' }, h('details', {}, h('summary', { style: 'cursor:pointer;font-weight:650' }, `Booking limits for ${id} (${lims.length} notes)`),
            h('div', { class: 'tbl-wrap' }, table([{ label: 'Request', key: 'case_id' }, { label: 'City', get: (l) => SCOPE[l.scope_id].region }, { label: 'Max spend', align: 'r', get: (l) => fmt.usd(l.max_spend_usd) },
              { label: 'Reported', get: (l) => fmt.date(l.reported_on) }, { label: 'Takes effect', get: (l) => fmt.date(l.effective_on) }, { label: 'Note', key: 'reason' }], lims.slice().sort((a2, b2) => a2.case_id.localeCompare(b2.case_id, undefined, { numeric: true }) || a2.reported_on.localeCompare(b2.reported_on)))),
            h('p', { class: 'fine', style: 'margin-top:8px' }, 'A later note replaces an earlier one. A note dated after a request’s cutoff can be cited but not used.')), h('p', { class: 'src' }, 'Source: ', h('code', {}, 'data/booking_limits.csv'))));
        }
        detail.append(grid);
      }
      if (scroll) detail.scrollIntoView({ block: 'start' });
    }
    showDetail(false);
    window.addEventListener('hashchange', () => { const id = location.hash.slice(1); if (ADS[id] && id !== state.ad) { state.ad = id; markCards(); showDetail(true); } });

    /* all tests */
    const testIds = uniq(S.ab_tests.map((t) => t.comparison_id)).sort((a, b) => num(a.replace('ab-test', 'x')) - num(b.replace('ab-test', 'x')));
    main.append(block('Head-to-head tests', 'A test only proves something if the two groups were assigned fairly. Two of these show the same spend and orders, yet only one is trustworthy.',
      h('div', { class: 'grid cols2' }, testIds.map(testCard)), h('p', { class: 'src', style: 'margin-top:14px;border-top:0' }, 'Source: ', h('code', {}, 'data/ab_tests.csv'), ' joined to ', h('code', {}, 'data/delivery_records.csv'))));
  }

  /* ---------- PERFORMANCE ---------- */
  function performance(main) {
    main.append(head('Starbucks', 'How the campaign performed', 'Spend, clicks, installs, first orders and uninstalls across the delivery records. Change the filters and every panel follows.'));
    const state = { city: 'All', eligible: false, repeats: false };
    const filters = h('div', { class: 'filters' }), out = h('div', {});
    main.append(filters, out);

    function draw() {
      filters.replaceChildren(
        h('div', { class: 'group', role: 'group', 'aria-label': 'City' }, h('span', { class: 'label' }, 'City'), ['All', ...CITIES].map((c) => chip(c, state.city === c, () => { state.city = c; draw(); }))),
        h('div', { class: 'group', role: 'group', 'aria-label': 'Records' }, h('span', { class: 'label' }, 'Records'),
          chip('Only placements the requests allow', state.eligible, () => { state.eligible = !state.eligible; draw(); }),
          chip('Count repeated records', state.repeats, () => { state.repeats = !state.repeats; draw(); })));
      const base = OWN.filter((d) => (state.repeats || d.unique) && (!state.eligible || d.eligible === 1));
      const recs = base.filter((d) => state.city === 'All' || d.region === state.city);
      out.replaceChildren();
      if (!recs.length) { out.append(h('p', { class: 'note' }, 'No records match these filters.')); return; }
      const P = pool(recs);
      out.append(h('div', { class: 'facts' },
        h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.int(P.n)), h('span', {}, 'delivery records')), h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.usd(P.spend)), h('span', {}, 'spent')),
        h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.int(P.ord)), h('span', {}, 'first orders')), h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.usd2(P.cpo)), h('span', {}, 'per first order')),
        h('div', { class: 'fact' }, h('b', { class: 'num' }, fmt.pct(P.unr)), h('span', {}, 'uninstalled within 7 days'))));

      /* conversion by city */
      const cityList = CITIES.map((c) => ({ c, p: pool(base.filter((d) => d.region === c)) })).filter((x) => x.p.n);
      const metrics = [
        ['Clicks per 100 views', 'ctr', 'Of everyone who saw the ad, how many tapped it.'], ['Installs per 100 clicks', 'c2i', 'Of those who clicked, how many installed the app.'],
        ['First orders per 100 installs', 'i2o', 'Of new installs, how many placed a first paid order.'], ['Uninstalls per 100 new installs (7 days)', 'unr', `Lower is better. Most requests allow at most ${LIMIT}.`]];
      const rates = (host) => {
        host.replaceChildren();
        metrics.forEach(([label, key, how]) => {
          const mx = Kit.niceTicks(0, Math.max(...cityList.map((x) => x.p[key]), 1), 4).pop();
          host.append(h('div', { class: 'rate-group' }, h('div', { class: 'rl' }, h('b', {}, label), h('span', { class: 'muted' }, ' — ', how, ` Bars run from 0 to ${mx}%.`)),
            cityList.map((x) => h('div', { class: 'rate-row' }, h('span', { class: 'rc' }, x.c, h('span', { class: 'muted' }, ` (${x.p.n})`)),
              h('div', { class: 'bar', role: 'img', 'aria-label': `${x.c} ${fmt.pct(x.p[key])}` }, h('i', { style: `width:${(100 * x.p[key] / mx).toFixed(1)}%` })), h('span', { class: 'rv num' }, fmt.pct(x.p[key]))))));
        });
      };
      const sea = cityList.find((x) => x.c === 'Seattle'), bos = cityList.find((x) => x.c === 'Boston');
      out.append(block('From view to first order', null, h('div', { class: 'grid' }, panel({
        title: sea && bos ? `Seattle turns ${fmt.pct(sea.p.i2o)} of installs into first orders; Boston turns ${fmt.pct(bos.p.i2o)}` : 'How many people make it from each step to the next',
        sub: 'Each row compares the cities. Numbers in brackets are delivery records. This panel ignores the city filter.', chart: rates,
        table: { columns: [{ label: 'City', get: (r) => r.c }, { label: 'Records', align: 'r', get: (r) => r.p.n }, ...metrics.map(([label, key]) => ({ label, align: 'r', get: (r) => fmt.pct(r.p[key]) }))], rows: cityList },
        source: ['data/delivery_records.csv'] }))));

      /* cost over time */
      const el = pool(base.filter((d) => d.eligible === 1)), ne = pool(base.filter((d) => d.eligible === 0));
      out.append(block('Cost over time', null, h('div', { class: 'grid' }, panel({
        title: el.cpo && ne.cpo ? `Records the requests mark not eligible look cheaper (${fmt.usd2(ne.cpo)} vs ${fmt.usd2(el.cpo)} per first order), but those requests cannot fund them` : 'Cost per first order, record by record',
        sub: `Each mark is one delivery record. ${recs.filter((r) => r.eligible === 0 && /existing app users|already placed/i.test(r.audience)).length} of the ${recs.filter((r) => r.eligible === 0).length} not-eligible records target people who already use the app, and others sit outside the assigned audience: not the new customers the campaign wants. Cheap is not the same as usable.`,
        legend: legend(),
        chart: (host) => scatter(host, { items: recs.filter((r) => r.cost_per_first_order !== null), x: (r) => r.delivery_date, y: (r) => r.cost_per_first_order, yFormat: (v) => '$' + v, yLabel: 'USD per first order', color: (r) => FAM[r.family].color, shape: (r) => SHAPE[r.region], hollow: (r) => r.eligible === 0, tip: recTip, aria: 'Cost per first order over time' }),
        table: { columns: recColumns, rows: recs.slice().sort(byDate) }, source: ['data/delivery_records.csv'] }))));

      /* uninstall */
      const over = recs.filter((r) => r.uninstall_rate_pct > LIMIT);
      const cats = OWN_ADS.filter((id) => recs.some((r) => r.ad_id === id)).map((id) => ({ key: id, label: id, sub: FAM[ADS[id].family].short, color: FAM[ADS[id].family].color }));
      out.append(block('Uninstalls', null, h('div', { class: 'grid' }, panel({
        title: `${over.length} of ${recs.length} records are above the ${LIMIT}% uninstall limit, so a request that sets that limit would reject them however cheap they are`,
        sub: 'Share of new installs that were uninstalled within 7 days. The dashed line is the limit most requests set (one request, case_04, allows 14%).',
        legend: legend(), chart: (host) => strip(host, { cats, items: recs, cat: (r) => r.ad_id, x: (r) => r.uninstall_rate_pct, color: (r) => FAM[r.family].color, shape: (r) => SHAPE[r.region], hollow: (r) => r.eligible === 0, tip: recTip,
          xFormat: (v) => v + '%', xLabel: 'Uninstalled within 7 days (% of new installs)', refs: [{ x: LIMIT, label: `${LIMIT}% limit` }], band: 46, aria: 'Seven-day uninstall rate by ad' }),
        table: { columns: recColumns, rows: recs.slice().sort((a, b) => b.uninstall_rate_pct - a.uninstall_rate_pct) }, source: ['data/delivery_records.csv', 'data/uninstall_reports.csv'] }))));

      /* spend */
      const spendRows = OWN_ADS.map((id) => ({ id, p: pool(recs.filter((d) => d.ad_id === id)) })).filter((x) => x.p.n).map((x) => ({ label: x.id, value: x.p.spend, color: FAM[ADS[x.id].family].color, tip: `<b>${x.id}</b> ${esc(FAM[ADS[x.id].family].short)}<br>${fmt.usd(x.p.spend)} across ${x.p.n} records<br>${fmt.int(x.p.ord)} first orders` }));
      out.append(block('Where the money went', null, h('div', { class: 'grid' }, panel({
        title: `${spendRows.slice().sort((a, b) => b.value - a.value).slice(0, 2).map((r) => r.label).join(' and ')} took ${fmt.pct(100 * spendRows.slice().sort((a, b) => b.value - a.value).slice(0, 2).reduce((a, r) => a + r.value, 0) / P.spend, 0)} of the spend`,
        sub: 'Spend per ad across the records shown. The other ads have only a few small records, so their numbers are less certain.',
        chart: (host) => bars(host, { rows: spendRows, valueFormat: (v) => fmt.usd(v), band: 30, aria: 'Spend per ad' }),
        table: { columns: [{ label: 'Ad', key: 'label' }, { label: 'Spend', align: 'r', get: (r) => fmt.usd(r.value) }], rows: spendRows }, source: ['data/delivery_records.csv'] }))));
    }
    draw();

    /* revisions and peers do not depend on the filters */
    const rev = OWN.filter((d) => d.revised).sort(byDate).map((d) => {
      const reps = S.outcomes.filter((o) => o.delivery_id === d.delivery_id && o.event === 'first_fulfilled_attributed_app_order');
      return { d, first: reps[0], last: reps[reps.length - 1] };
    });
    main.append(block('Results can change after the first report', 'Counts arrive as running totals and some are corrected later. A request may only use what had been reported by its cutoff, so the same record can give different answers on different dates.',
      h('div', { class: 'grid' }, panel({
        title: `${rev.length} first-order counts were revised after their first report; ${rev.filter((r) => r.first.count !== null && r.last.count < r.first.count).length} went down`,
        sub: 'The reason is the report’s own note.',
        chart: (host) => host.append(table([{ label: 'Delivery', get: (r) => r.d.delivery_id }, { label: 'Ad', get: (r) => r.d.ad_id }, { label: 'City', get: (r) => r.d.region },
          { label: 'First report', get: (r) => (r.first.count === null ? 'no count yet (' + fmt.date(r.first.reported_on) + ')' : `${fmt.int(r.first.count)} on ${fmt.date(r.first.reported_on)}`) },
          { label: 'Later report', get: (r) => `${fmt.int(r.last.count)} on ${fmt.date(r.last.reported_on)}` }, { label: 'Why', get: (r) => r.last.measurement_definition || r.first.measurement_definition || '–' }], rev)),
        source: ['data/outcome_reports.csv'] }))));
    main.append(block('Peer context: the Dunkin’ ad', 'The agent sees these as background only and never funds them.', h('div', { class: 'grid' }, panel({
      title: `${PEER.length} delivery records of one Dunkin’ ad in ${uniq(PEER.map((d) => d.region)).join(', ')}`, sub: 'Spend and first orders reported for the peer ad.',
      chart: (host) => host.append(table([{ label: 'Delivery', key: 'delivery_id' }, { label: 'City', key: 'region' }, { label: 'Date', get: (r) => fmt.date(r.delivery_date) }, { label: 'Spend', align: 'r', get: (r) => fmt.usd2(r.spend_usd) },
        { label: 'First orders', align: 'r', get: (r) => fmt.int(r.first_orders) }, { label: 'Cost per first order', align: 'r', get: (r) => fmt.usd2(r.cost_per_first_order) }], PEER.slice().sort(byDate))), source: ['data/delivery_records.csv (peer = 1)'] }))));
  }

  /* ---------- QUESTIONS & AGENT ---------- */
  function questions(main) {
    main.append(head('Starbucks', 'Questions and the agent’s answers', `${S.requests.length} requests ask about this campaign. Open one to see the settings, what the agent could see at the cutoff, and the plan it wrote.`));
    const obj = {};
    S.requests.forEach((r) => { obj[r.objective] = (obj[r.objective] || 0) + 1; });
    const budgets = S.requests.map((r) => +r.budget_usd);
    main.append(h('div', { class: 'facts' },
      h('div', { class: 'fact' }, h('b', { class: 'num' }, S.requests.length), h('span', {}, `requests (${S.requests.filter((r) => r.split === 'scored').length} scored, ${S.requests.filter((r) => r.split === 'sample').length} samples)`)),
      h('div', { class: 'fact' }, h('b', { class: 'num' }, `${fmt.usd(Math.min(...budgets))} – ${fmt.usd(Math.max(...budgets))}`), h('span', {}, 'budget in a request')),
      h('div', { class: 'fact' }, h('b', { class: 'num' }, `${obj.cost_per_outcome || 0} / ${obj.max_confirmed_outcomes || 0}`), h('span', {}, 'lowest cost vs most confirmed orders')),
      h('div', { class: 'fact' }, h('b', { class: 'num' }, S.agent_answers.length), h('span', {}, 'answers by our agent'))));
    main.append(h('p', { class: 'note' }, 'An allocation is the amount the agent would book on one ad in one placement. Whatever is not booked stays unallocated, which is a valid answer when the evidence or a limit does not allow more.'));
    const state = { split: 'all' }, filters = h('div', { class: 'filters' }), list = h('div', { style: 'margin-top:8px' });
    main.append(filters, list);

    const answerOf = (id) => S.agent_answers.find((a) => a.case_id === id) || S.sample_answers.find((a) => a.case_id === id);
    function allocChips(ans) {
      return h('div', { class: 'alloc' }, ans.allocations.length ? ans.allocations.map((al) => {
        const sc = SCOPE[al.scope.scope_id] || {}, ad = ADS[al.ad_variant_id];
        return h('div', { class: 'a', style: '--c:' + (ad ? FAM[ad.family].color : 'var(--peer)') }, h('b', {}, fmt.usd(al.allocation_usd)), ` on ${al.ad_variant_id}`, h('div', { class: 'fine' }, `${sc.region || al.scope.scope_id} · ${sc.platform || ''} · ${ad ? ad.family : ''}`));
      }) : h('span', { class: 'muted' }, 'Nothing booked'), h('div', { class: 'a', style: '--c:var(--axis)' }, h('b', {}, fmt.usd(ans.unallocated_budget_usd)), ' unallocated'));
    }
    function row(r) {
      const ans = answerOf(r.case_id), mine = OWN.filter((d) => d.case_id === r.case_id), seen = mine.filter((d) => d.delivery_date <= r.as_of);
      const reps = S.outcomes.filter((o) => mine.some((d) => d.delivery_id === o.delivery_id)), repSeen = reps.filter((o) => o.reported_on <= r.as_of);
      const plain = { cost_per_outcome: 'Lowest cost per first order', max_confirmed_outcomes: 'Most confirmed first orders' }[r.objective] || r.objective;
      return h('details', { class: 'req', id: r.case_id },
        h('summary', {}, h('b', {}, r.case_id), h('span', { class: 'muted num' }, fmt.day(r.as_of)), h('span', { class: 'q' }, r.question), h('span', { class: 'num' }, fmt.usd(+r.budget_usd)),
          ans ? tag('', '', r.split === 'scored' ? 'agent answer' : 'sample answer') : tag('', '', 'no answer here')),
        h('div', { class: 'body' },
          h('p', {}, r.question),
          h('dl', { class: 'kv' }, h('dt', {}, 'Cutoff'), h('dd', {}, `${fmt.date(r.as_of)} (nothing dated later may be used)`), h('dt', {}, 'Decide by'), h('dd', {}, fmt.date(r.decision_deadline)),
            h('dt', {}, 'Budget'), h('dd', {}, fmt.usd(+r.budget_usd)), h('dt', {}, 'Wants'), h('dd', {}, plain),
            h('dt', {}, 'Limit'), h('dd', {}, `Uninstall rate ${r.secondary_operator} ${+r.secondary_limit_pct}% within 7 days`),
            h('dt', {}, 'Visible at cutoff'), h('dd', {}, `${seen.length} of ${mine.length} delivery records, ${repSeen.length} of ${reps.length} result reports`),
            h('dt', {}, 'Split'), h('dd', {}, r.split === 'scored' ? 'scored (answer submitted in output.csv)' : 'sample (a reference answer is included)')),
          ans ? h('div', {}, h('p', { class: 'fine', style: 'margin-bottom:8px' }, ans.source), allocChips(ans), h('p', { class: 'rationale', style: 'margin-top:10px' }, ans.rationale)) : null));
    }
    function draw() {
      filters.replaceChildren(h('div', { class: 'group', role: 'group', 'aria-label': 'Requests' }, h('span', { class: 'label' }, 'Show'),
        [['all', 'All'], ['scored', 'Scored'], ['sample', 'Samples']].map(([k, l]) => chip(l, state.split === k, () => { state.split = k; draw(); }))));
      list.replaceChildren(...S.requests.filter((r) => state.split === 'all' || r.split === state.split).map(row));
    }
    draw();
    main.append(h('p', { class: 'src', style: 'margin-top:14px;border-top:0' }, 'Source: ', h('code', {}, 'data/requests.csv'), ', ', h('code', {}, 'data/answers.csv'), ' (the scored answers come from the submission file ', h('span', { class: 'code' }, 'output.csv'), ', the sample answers from ', h('span', { class: 'code' }, 'dataset/sample_output.csv'), ')'));
    const target = location.hash.slice(1);
    if (target && document.getElementById(target)) { const d = document.getElementById(target); d.open = true; d.scrollIntoView(); }
  }

  const page = document.body.dataset.page, main = document.querySelector('main');
  ({ index: overview, ads, performance, questions })[page](main);
  chrome(page);
})();
