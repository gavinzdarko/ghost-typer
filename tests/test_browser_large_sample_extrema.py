"""Long capture histories must not exceed JavaScript's argument-count limit."""
from test_core_browser_capture import pytestmark, run


def test_freeform_large_pause_and_burst_histories_can_finish_and_export():
    run("freeform.html", """
key('typing-area', 'a', 100);
for (let i = 0; i < 150000; i++) {
  pauses.push(i === 149999 ? 7250 : 600);
  bursts.push({len: i === 149999 ? 4000 : 4, avg: 80});
}
now = 1100;
showResults();
assert.equal(finished, true);
assert.equal(element('results').style.display, 'block');
assert.ok(element('t-pauses').innerHTML.includes('<td>Longest</td><td>7250ms</td>'));
const config = element('t-config').innerHTML;
assert.ok(config.includes('<td>burst_length_max</td><td>3600</td>'));
assert.ok(config.includes('<td>pause_duration_min</td><td>0.6s</td>'));
assert.ok(config.includes('<td>pause_duration_max</td><td>7.3s</td>'));
assert.equal(buildJSON().bursts.count, 150000);
""")


def test_prompt_large_histories_can_render_summary_chart_and_export():
    run("index.html", """
key('typing-input', 'a', 100);
for (let i = 0; i < 150000; i++) {
  pauses.push({duration: i === 149999 ? 7250 : 600, context: 'word-start'});
  bursts.push({length: i === 149999 ? 4000 : 4, avgIki: i === 149999 ? 40 : 80});
  corrections.push({charsBeforeNoticing: i === 149999 ? 9 : 2});
  wpmOverTime.push({time: i, wpm: i === 149999 ? 120 : 60, errorRate: .1});
}
const points = [];
const context = new Proxy({}, {get: (_, name) => (...args) => {
  if (['moveTo', 'lineTo', 'arc'].includes(name)) points.push(args.slice(0, 2));
}});
element('fatigue-chart').getContext = () => context;
element('fatigue-chart').offsetWidth = 400;
now = 1100;
finish();
assert.equal(finished, true);
assert.ok(element('summary').classList.contains('visible'));
assert.ok(element('pause-table').innerHTML.includes('<td>Longest Pause</td><td>7250 ms</td>'));
assert.ok(element('burst-table').innerHTML.includes('<td>Fastest Burst IKI</td><td>40 ms</td>'));
assert.ok(points.length > 150000);
assert.ok(points.every(point => point.every(Number.isFinite)));
const config = buildConfigJSON();
assert.equal(config.ghost_typer_settings.correction_delay_chars_max, 6);
assert.equal(config.ghost_typer_settings.burst_length_max, 30);
assert.equal(config.measured_data.bursts.avg_length, 4);
""")


def test_freeform_extrema_keep_empty_fallbacks_and_ordinary_values():
    run("freeform.html", """
key('typing-area', 'a', 100);
now = 1100;
showResults();
let config = element('t-config').innerHTML;
assert.ok(element('t-pauses').innerHTML.includes('<td>Longest</td><td>0ms</td>'));
assert.ok(config.includes('<td>burst_length_max</td><td>15</td>'));
assert.ok(config.includes('<td>pause_duration_min</td><td>1.5s</td>'));
assert.ok(config.includes('<td>pause_duration_max</td><td>5.0s</td>'));
reset();
key('typing-area', 'a', 100);
pauses.push(800, 6000);
bursts.push({len: 7, avg: 80}, {len: 10, avg: 100});
now = 1100;
showResults();
config = element('t-config').innerHTML;
assert.ok(config.includes('<td>burst_length_max</td><td>12</td>'));
assert.ok(config.includes('<td>pause_duration_min</td><td>0.8s</td>'));
assert.ok(config.includes('<td>pause_duration_max</td><td>6.0s</td>'));
""")


def test_prompt_extrema_keep_empty_fallbacks_and_ordinary_values():
    run("index.html", """
key('typing-input', 'a', 100);
now = 1100;
showSummary();
assert.ok(element('pause-table').innerHTML.includes('<td>Longest Pause</td><td>0 ms</td>'));
assert.ok(element('burst-table').innerHTML.includes('<td>Fastest Burst IKI</td><td>N/A</td>'));
let config = buildConfigJSON();
assert.equal(config.ghost_typer_settings.correction_delay_chars_max, 4);
assert.equal(config.ghost_typer_settings.burst_length_max, 17);
pauses.push({duration: 6000, context: 'word-start'});
bursts.push({length: 7, avgIki: 80}, {length: 10, avgIki: 100});
corrections.push({charsBeforeNoticing: 3});
showSummary();
assert.ok(element('pause-table').innerHTML.includes('<td>Longest Pause</td><td>6000 ms</td>'));
assert.ok(element('burst-table').innerHTML.includes('<td>Fastest Burst IKI</td><td>80 ms</td>'));
config = buildConfigJSON();
assert.equal(config.ghost_typer_settings.correction_delay_chars_max, 3);
assert.equal(config.ghost_typer_settings.burst_length_max, 12);
""")
